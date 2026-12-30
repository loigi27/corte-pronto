"""Private upload and delivery service for the Corte Pronto workspace."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shutil
from threading import Lock, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from editor import run_queue


STUDIO = Path(__file__).resolve().parent
JOBS = Path(os.environ.get("CORTE_JOBS", "/workspace/corte-pronto-edicoes"))
THREAD_ID = os.environ.get("CORTE_CHAT_THREAD", "")
THREAD_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
LIMIT = 5_000_000_000
CHUNK = 8 * 1024 * 1024
BLOCK = 128 * 1024
LOCK = Lock()
JOB_ROUTE = re.compile(r"/api/video/([0-9a-f]{32})")
EDIT_ROUTE = re.compile(r"/api/video/([0-9a-f]{32})/montagens(?:/([0-9a-f]{32}))?")
EDIT_OUTPUT = re.compile(r"/montagens/([0-9a-f]{32})/([0-9a-f]{32})/(video-editado\.mp4|thumbnail\.jpg)")
OUTPUT_ROUTE = re.compile(
    r"/(resultado|midia)/([0-9a-f]{32})/(video-editado\.mp4|thumbnail\.jpg|titulo\.txt)"
)
OUTPUTS = ("video-editado.mp4", "thumbnail.jpg", "titulo.txt")


class RequestError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        payload = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_file(self, path, download=False, media=False):
        with path.open("rb") as file:
            size = path.stat().st_size
            start, end = 0, size - 1
            byte_range = self.headers.get("Range") if media else None
            if byte_range:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range)
                if match and match[1]:
                    start = int(match[1])
                    if match[2]:
                        end = min(end, int(match[2]))
                elif match and match[2]:
                    start = max(0, size - int(match[2]))
                else:
                    start = size
                if not 0 <= start <= end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if byte_range else 200)
            if media:
                self.send_header("Accept-Ranges", "bytes")
            if byte_range:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
            self.end_headers()
            file.seek(start)
            remaining = end - start + 1
            while remaining:
                block = file.read(min(BLOCK, remaining))
                if not block:
                    return
                self.wfile.write(block)
                remaining -= len(block)

    def do_GET(self):
        route = urlsplit(self.path).path
        try:
            if route == "/":
                panel = (STUDIO / "review.html").read_text(encoding="utf-8")
                page = (STUDIO / "index.html").read_text(encoding="utf-8")
                payload = page.replace("<!-- review-panel -->", panel).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return
            if route in ("/review.js", "/studio.js", "/timeline.js", "/studio.css"):
                self.send_file(STUDIO / route[1:])
                return
            output = OUTPUT_ROUTE.fullmatch(route)
            if output:
                self.send_file(JOBS / output[2] / "resultado" / output[3],
                               download=output[1] == "resultado", media=True)
                return
            exported = EDIT_OUTPUT.fullmatch(route)
            if exported:
                job, version, name = exported.groups()
                self.send_file(JOBS / job / "montagens" / version / "resultado" / name,
                               download=True, media=True)
                return
            version = EDIT_ROUTE.fullmatch(route)
            if version and version[2]:
                job, identifier = version.groups()
                directory = JOBS / job / "montagens" / identifier
                if not (directory / "plano.json").is_file():
                    raise FileNotFoundError
                state = directory / "edicao.estado"
                self.reply(200, {"id": identifier, "estado": state.read_text() if state.exists() else "na-fila"})
                return
            match = JOB_ROUTE.fullmatch(route)
            if match:
                self.reply(200, self.job_status(match[1]))
                return
            self.reply(404, {"erro": "Página indisponível."})
        except FileNotFoundError:
            self.reply(404, {"erro": "Arquivo indisponível."})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        match = EDIT_ROUTE.fullmatch(self.path)
        if match and match[2] is None:
            self.mutate(lambda: self.create_edit(match[1]))
        else:
            self.mutate(self.create_upload)

    def do_PUT(self):
        self.mutate(self.write_chunk)

    def mutate(self, action):
        self.close_connection = True
        try:
            if self.headers.get("X-Corte-Studio") != "1":
                raise RequestError(403, "Abra o formulário do Corte Pronto.")
            self.reply(200, action())
        except RequestError as error:
            self.reply(error.status, {"erro": str(error)})
        except FileNotFoundError:
            self.reply(404, {"erro": "Envio indisponível."})
        except (ValueError, UnicodeDecodeError):
            self.reply(400, {"erro": "Dados de envio inválidos."})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.reply(507, {"erro": "O ambiente não conseguiu gravar o vídeo."})

    def metadata(self, job):
        return json.loads((job / "envio.json").read_text(encoding="utf-8"))

    def job_status(self, identifier):
        job = JOBS / identifier
        meta = self.metadata(job)
        source = job / "fonte"
        state = job / "edicao.estado"
        results = [name for name in OUTPUTS if (job / "resultado" / name).is_file()]
        phase = "concluido" if len(results) == len(OUTPUTS) else (
            state.read_text(encoding="utf-8") if state.exists() else "na-fila"
        )
        return {
            "id": identifier,
            "chat": f"codex://threads/{THREAD_ID}" if THREAD_PATTERN.fullmatch(THREAD_ID) else None,
            "nome": meta["nome"],
            "tamanho": meta["tamanho"],
            "recebido": source.stat().st_size if source.exists() else (job / "parcial").stat().st_size,
            "pronto": source.exists(),
            "resultados": results,
            "edicao": phase,
        }

    def create_edit(self, job_id):
        source = JOBS / job_id / "resultado" / "video-editado.mp4"
        if not source.is_file():
            raise RequestError(404, "Conclua a edição inicial primeiro.")
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= 16384:
            raise RequestError(400, "Montagem inválida.")
        plan = json.loads(self.rfile.read(length))
        if not isinstance(plan, dict):
            raise RequestError(400, "Montagem inválida.")
        clips = plan.get("clips")
        if not isinstance(clips, list) or not 1 <= len(clips) <= 32:
            raise RequestError(400, "A montagem precisa ter entre 1 e 32 clipes.")

        def finite(value):
            return type(value) in (float, int) and -1e7 < value < 1e7 and math.isfinite(value)

        for clip in clips:
            if not isinstance(clip, dict):
                raise RequestError(400, "Clipe inválido.")
            start, end, transition = (clip.get(key) for key in ("start", "end", "transition"))
            if not all(map(finite, (start, end, transition))) or not (
                0 <= start < end and 0 <= transition <= 0.5
            ):
                raise RequestError(400, "Os tempos da montagem são inválidos.")
        for field, size in (("title", 120), ("cover_text", 32)):
            value = plan.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > size:
                raise RequestError(400, "Confira o título e o texto da thumbnail.")
        if not finite(plan.get("thumbnail_at")):
            raise RequestError(400, "O quadro da thumbnail é inválido.")
        identifier = uuid4().hex
        directory = JOBS / job_id / "montagens" / identifier
        directory.mkdir(mode=0o700, parents=True)
        os.link(source, directory / "base.mp4")
        pending = directory / "plano.tmp"
        pending.write_text(json.dumps(plan), encoding="utf-8")
        pending.replace(directory / "plano.json")
        return {"id": identifier, "estado": "na-fila"}

    def create_upload(self):
        if self.path != "/api/video":
            raise RequestError(404, "Página indisponível.")
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= 4096:
            raise RequestError(400, "Identifique o arquivo a enviar.")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise RequestError(400, "Dados de envio inválidos.")
        name, size = data.get("nome"), data.get("tamanho")
        if not isinstance(name, str) or not name or type(size) is not int or not 0 < size <= LIMIT:
            raise RequestError(413, "Escolha um vídeo de até 5 GB.")
        with LOCK:
            if size > shutil.disk_usage(JOBS).free:
                raise RequestError(507, "O ambiente está sem espaço para este vídeo.")
            identifier = uuid4().hex
            job = JOBS / identifier
            job.mkdir(mode=0o700)
            (job / "envio.json").write_text(
                json.dumps({"nome": name[:255], "tamanho": size}), encoding="utf-8"
            )
            (job / "parcial").touch()
        return {"id": identifier, "parte": CHUNK}

    def write_chunk(self):
        match = JOB_ROUTE.fullmatch(self.path)
        if not match:
            raise RequestError(404, "Envio indisponível.")
        length = int(self.headers.get("Content-Length", 0))
        offset = int(self.headers.get("Upload-Offset", -1))
        if not 0 < length <= CHUNK or offset < 0:
            raise RequestError(400, "Parte do vídeo inválida.")
        job = JOBS / match[1]
        with LOCK:
            status = self.job_status(match[1])
            if status["pronto"] or offset != status["recebido"]:
                raise RequestError(409, "Atualize a posição do envio.")
            if offset + length > status["tamanho"]:
                raise RequestError(413, "A parte excede o tamanho declarado.")
            partial = job / "parcial"
            with partial.open("r+b") as file:
                file.seek(offset)
                remaining = length
                try:
                    while remaining:
                        block = self.rfile.read(min(BLOCK, remaining))
                        if not block:
                            raise RequestError(400, "O envio desta parte foi interrompido.")
                        file.write(block)
                        remaining -= len(block)
                except (OSError, RequestError):
                    file.truncate(offset)
                    raise
            if offset + length == status["tamanho"]:
                partial.rename(job / "fonte")
            return self.job_status(match[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    JOBS.mkdir(mode=0o700, parents=True, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    Thread(target=run_queue, args=(JOBS,), daemon=True).start()
    server.serve_forever()
