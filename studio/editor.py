"""Serial background editor for completed studio uploads."""

import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

RENDER = Path(__file__).resolve().parents[1] / "skills/editar-video/scripts/render.py"
OUTPUTS = ("video-editado.mp4", "thumbnail.jpg", "titulo.txt")


def publish_state(job, phase):
    temporary = job / "edicao.tmp"
    temporary.write_text(phase, encoding="utf-8")
    temporary.replace(job / "edicao.estado")


def build_plan(source, filename):
    result = subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file",
        "-format_whitelist", "mov,matroska,avi,mpegts,mpeg,flv,ogg",
        "-show_entries", "stream=codec_type:format=duration", "-of", "json", source,
    ])
    info = json.loads(result)
    duration = float(info["format"]["duration"])
    if not any(stream["codec_type"] == "video" for stream in info["streams"]) or duration < 0.1:
        raise ValueError("Sem vídeo utilizável.")
    label = " ".join(re.sub(r"[_-]+", " ", Path(filename).stem).split())
    generic = label.lower() in {"proxy", "video", "vídeo", "fonte", "clip", ""}
    title = "Melhores momentos" if generic else f"Melhores momentos de {label[:75]}"
    clips = [{"start": 0, "end": duration}]
    if duration > 35:
        scan = subprocess.run([
            "ffmpeg", "-nostdin", "-hide_banner", "-v", "info", "-threads", "2",
            "-filter_threads", "2", "-i", source, "-an",
            "-vf", "scale=256:-2,fps=3,select='gt(scene,0.20)',showinfo",
            "-f", "null", "-",
        ], capture_output=True, text=True, check=True)
        changes = [float(value) for value in re.findall(r"pts_time:([0-9.]+)", scan.stderr)]
        count = min(8, max(3, int(duration / 30)))
        window = duration / count
        clips = []
        for index in range(count):
            lower, upper = index * window, (index + 1) * window
            midpoint = (lower + upper) / 2
            candidates = [point for point in changes if lower + 1 <= point <= upper - 2]
            event = min(candidates, key=lambda point: abs(point - midpoint), default=midpoint)
            start = max(lower, min(event - 2, upper - 8))
            clips.append({"start": start, "end": min(start + 8, upper),
                          "transition": 0.25 if index else 0})
    clip = clips[0]
    return {
        "title": title,
        "cover_text": "MELHORES MOMENTOS",
        "thumbnail_at": min(2, (clip["end"] - clip["start"]) / 2),
        "clips": clips,
    }


def edit(job):
    publish_state(job, "analisando")
    filename = json.loads((job / "envio.json").read_text(encoding="utf-8"))["nome"]
    source = job / "fonte"
    plan = build_plan(source, filename)
    publish_state(job, "editando")
    with tempfile.TemporaryDirectory(prefix="render-", dir=job) as temp:
        plan_path = Path(temp) / "plano.json"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        rendered = Path(temp) / "entrega"
        args = [sys.executable, RENDER, source, plan_path, rendered]
        narration = job / "narracao.wav"
        if narration.is_file():
            args += ["--narration", narration]
        subprocess.run(args, check=True)
        rendered.rename(job / "resultado")
    publish_state(job, "concluido")


def render_manual_edits(job):
    revisions = job / "montagens"
    if not revisions.is_dir():
        return
    for version in sorted(revisions.iterdir()):
        plan = version / "plano.json"
        if not plan.is_file():
            continue
        state = version / "edicao.estado"
        if state.exists() and state.read_text(encoding="utf-8") in ("concluido", "erro"):
            continue
        try:
            publish_state(version, "editando")
            if not (version / "resultado").is_dir():
                with tempfile.TemporaryDirectory(prefix="render-", dir=version) as temp:
                    rendered = Path(temp) / "resultado"
                    subprocess.run([
                        sys.executable, RENDER, version / "base.mp4", plan, rendered,
                    ], check=True)
                    rendered.rename(version / "resultado")
            publish_state(version, "concluido")
        except (OSError, ValueError, subprocess.SubprocessError):
            logging.exception("Falha ao exportar %s", version.name)
            publish_state(version, "erro")


def run_queue(root):
    while True:
        for job in sorted(root.iterdir()):
            if not re.fullmatch(r"[0-9a-f]{32}", job.name) or not (job / "fonte").is_file():
                continue
            if all((job / "resultado" / name).is_file() for name in OUTPUTS):
                render_manual_edits(job)
                continue
            state = job / "edicao.estado"
            if state.exists() and state.read_text(encoding="utf-8") == "erro":
                continue
            try:
                edit(job)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                logging.exception("Falha na edição %s", job.name)
                publish_state(job, "erro")
        time.sleep(2)
