"""Render an edit plan from one video and an optional timed narration WAV."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile


FPS = 30
MAX_SOURCE_BYTES = 5_000_000_000


def ffmpeg(*args, cwd=None):
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-filter_threads", "2", "-filter_complex_threads", "2", *map(str, args)],
        cwd=cwd,
        check=True,
    )


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path,
    ]))


def frame_number(seconds):
    seconds = float(seconds)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Os tempos precisam ser finitos e positivos ou zero.")
    return round(seconds * FPS)


def read_timeline(plan, source_duration):
    clips = []
    for entry in plan["clips"]:
        start = frame_number(entry["start"])
        end = frame_number(entry["end"])
        overlap = frame_number(entry.get("transition", 0))
        length = end - start
        previous_available = clips[-1][1] - clips[-1][2] if clips else 0
        if length <= 0 or end > frame_number(source_duration):
            raise ValueError("Trecho fora da duração da fonte.")
        if overlap and overlap >= min(length, previous_available):
            raise ValueError("A transição precisa caber nos dois trechos.")
        clips.append((start, length, overlap))
    if not clips:
        raise ValueError("O plano precisa de pelo menos um trecho.")
    return clips


def make_segment(source, start, length, has_audio, path):
    duration = length / FPS
    args = ["-ss", start / FPS, "-i", source]
    if not has_audio:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    ffmpeg(
        *args, "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
        "-vf", "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p,"
        "tpad=stop_mode=clone:stop_duration=0.1",
        "-af", "aresample=48000:async=1:first_pts=0,apad",
        "-t", duration, "-c:v", "libx264", "-preset", "fast", "-crf", 17,
        "-ac", 2, "-c:a", "pcm_s16le", path,
    )


def make_video(paths, clips, narration, output):
    inputs = []
    filters = []
    for index, path in enumerate(paths):
        inputs += ["-i", path]
        filters += [
            f"[{index}:v]format=yuv444p,setpts=PTS-STARTPTS,fps={FPS}[v{index}]",
            f"[{index}:a]atrim=end_sample={clips[index][1]*1600},"
            f"asetpts=PTS-STARTPTS[a{index}]",
        ]
    timeline = clips[0][1]
    video, audio = "v0", "a0"
    for index, (_, length, overlap) in enumerate(clips[1:], 1):
        next_video, next_audio = f"mv{index}", f"ma{index}"
        if overlap:
            filters += [
                f"[{video}][v{index}]xfade=transition=fade:duration={overlap/FPS:.9f}:"
                f"offset={(timeline-overlap)/FPS:.9f},fps={FPS}[{next_video}]",
                f"[{audio}][a{index}]acrossfade=ns={overlap*1600}[{next_audio}]",
            ]
        else:
            filters.append(
                f"[{video}][{audio}][v{index}][a{index}]concat=n=2:v=1:a=1"
                f"[joined{index}][{next_audio}]"
            )
            filters.append(f"[joined{index}]fps={FPS}[{next_video}]")
        timeline += length - overlap
        video, audio = next_video, next_audio
    duration = timeline / FPS
    if narration:
        inputs += ["-i", narration]
        filters.extend([
            f"[{len(paths)}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"loudnorm=I=-17:TP=-2:LRA=9,aresample=48000,apad,atrim=duration={duration},"
            "asplit[voice][key]",
            f"[{audio}][key]sidechaincompress=threshold=0.025:ratio=8:"
            "attack=12:release=260[ducked]",
            "[ducked][voice]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.9:level=false[mix]",
        ])
        audio = "mix"
    ffmpeg(
        *inputs, "-filter_complex", ";".join(filters), "-map", f"[{video}]",
        "-map", f"[{audio}]", "-t", duration, "-c:v", "libx264", "-preset", "fast",
        "-crf", 18, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", output,
    )
    return duration


def make_thumbnail(video, when, text, output, work):
    (work / "cover.txt").write_text(" ".join(text.split()), encoding="utf-8")
    ffmpeg(
        "-ss", when, "-i", video, "-frames:v", 1, "-update", 1,
        "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,"
        "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x131722,setsar=1,"
        "drawbox=x=0:y=ih-160:w=iw:h=160:color=0x101522@0.88:t=fill,"
        "drawtext=font='DejaVu Sans':textfile=cover.txt:expansion=none:"
        "fontcolor=white:fontsize=56:x=(w-tw)/2:y=h-100",
        "-q:v", 2, output, cwd=work,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--narration", type=Path)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    if not source.is_file():
        parser.error("Informe o caminho de um arquivo de vídeo.")
    if source.stat().st_size > MAX_SOURCE_BYTES:
        parser.error("O vídeo de origem pode ter até 5 GB (5.000.000.000 bytes).")
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    info = probe(source)
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    clips = read_timeline(plan, float(info["format"]["duration"]))
    duration = sum(length - overlap for _, length, overlap in clips) / FPS
    if args.narration:
        narration_duration = float(probe(args.narration)["format"]["duration"])
        if narration_duration > duration + 1 / FPS:
            raise ValueError("A narração excede a duração do vídeo editado.")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as directory:
        work = Path(directory)
        paths = [work / f"clip-{index}.mkv" for index in range(len(clips))]
        for (start, length, _), path in zip(clips, paths):
            make_segment(source, start, length, has_audio, path)
        video = work / "video-editado.mp4"
        duration = make_video(paths, clips, args.narration, video)
        when = min(max(0, float(plan["thumbnail_at"])), duration - 1 / FPS)
        make_thumbnail(video, when, plan["cover_text"], work / "thumbnail.jpg", work)
        (work / "titulo.txt").write_text(plan["title"].strip() + "\n", encoding="utf-8")
        for name in ("video-editado.mp4", "thumbnail.jpg", "titulo.txt"):
            (work / name).rename(output / name)


if __name__ == "__main__":
    main()
