"""MCP Apps entrypoint for reviewing a finished edit on this Codex executor."""

import base64
import binascii
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from remote_media import media_url

STUDIO = Path(__file__).resolve().parent
JOBS = Path(os.environ.get("CORTE_JOBS", "/workspace/corte-pronto-edicoes"))
ORIGIN = os.environ.get(
    "CORTE_STUDIO_ORIGIN",
    "https://localhost.invalid",
).rstrip("/")
parsed = urlsplit(ORIGIN)
if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
    raise ValueError("CORTE_STUDIO_ORIGIN deve indicar a origem HTTPS do estúdio.")

URI = "ui://corte-pronto/revisao.html"
NAME = "abrir_revisao"
MIME = "text/html;profile=mcp-app"
PROTOCOLS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "corte-pronto-revisao", "version": "0.8.2"}
ID_PATTERN = r"^[0-9a-f]{32}$"
ID_SCHEMA = {"type": "string", "pattern": ID_PATTERN}
STUDIO_API = f"http://127.0.0.1:{int(os.environ.get('CORTE_STUDIO_PORT', '3000'))}"
EXPORT = "exportar_montagem"
STATUS = "status_montagem"


def text_result(message):
    return {"content": [{"type": "text", "text": message}]}


def editor_html():
    panel = (STUDIO / "review.html").read_text(encoding="utf-8")
    css = (STUDIO / "studio.css").read_text(encoding="utf-8")
    editor = (STUDIO / "review.js").read_text(encoding="utf-8")
    bridge = (STUDIO / "chat-app.js").read_text(encoding="utf-8")
    timeline = (STUDIO / "timeline.js").read_text(encoding="utf-8")
    upload = (STUDIO / "chat-upload.html").read_text(encoding="utf-8")
    upload_script = (STUDIO / "chat-upload.js").read_text(encoding="utf-8")
    return (
        '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Corte Pronto</title><style>{css}"
        "main{margin:12px auto;}.review{padding:0;}</style>"
        '<main><p id="chat-status" role="status">Abrindo revisão…</p>'
        f"{upload}{panel}</main><script>{editor}\n{bridge}\n{timeline}\n{upload_script}</script></html>"
    )


def studio_call(path, payload=None, *, chunk=None, offset=None):
    data = json.dumps(payload).encode() if payload is not None else chunk
    headers = {"X-Corte-Studio": "1", "Content-Type": "application/json"}
    if chunk is not None:
        headers["Content-Type"] = "application/octet-stream"
        headers["Upload-Offset"] = str(offset)
    request = Request(STUDIO_API + path, data=data, headers=headers,
                      method="PUT" if chunk is not None else None)
    try:
        with urlopen(request, timeout=8) as response:
            return json.load(response)
    except HTTPError as error:
        raise ValueError(json.load(error).get("erro", "O estúdio recusou a montagem.")) from error
    except URLError as error:
        raise ValueError("O serviço privado de edição está indisponível.") from error


def validated_id(identifier):
    if not isinstance(identifier, str) or not re.fullmatch(ID_PATTERN, identifier):
        raise ValueError("ID de edição inválido.")
    return identifier


def completed(job):
    output = job / "resultado"
    return all((output / name).is_file() for name in ("video-editado.mp4", "thumbnail.jpg"))


def review(arguments):
    identifier = arguments.get("id")
    if identifier is None:
        latest = max(
            (job for job in JOBS.iterdir() if re.fullmatch(ID_PATTERN, job.name) and completed(job)),
            key=lambda job: (job / "resultado" / "video-editado.mp4").stat().st_mtime,
            default=None,
        ) if JOBS.is_dir() else None
        if latest is None:
            return text_result("Ainda não há vídeo editado. Anexe um vídeo nesta conversa.")
        identifier = latest.name
    identifier = validated_id(identifier)
    if not completed(JOBS / identifier):
        raise ValueError("A edição ainda não está disponível neste ambiente.")
    media = f"/midia/{identifier}"
    download = f"/resultado/{identifier}"
    return {
        **text_result(f"Editor da edição {identifier}."),
        "structuredContent": {"id": identifier, "video": media_url(ORIGIN, f"{media}/video-editado.mp4"),
                              "thumbnail": media_url(ORIGIN, f"{media}/thumbnail.jpg"), "manual": True,
                              "downloads": {"video": media_url(ORIGIN, f"{download}/video-editado.mp4"),
                                            "thumbnail": media_url(ORIGIN, f"{download}/thumbnail.jpg"),
                                            "title": media_url(ORIGIN, f"{download}/titulo.txt")}},
    }


def app_tool(name, description, properties, required, read_only=False):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": required, "additionalProperties": False},
            "annotations": {"readOnlyHint": read_only, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}}}


def upload_tool(name, arguments):
    if name == "iniciar_envio":
        return studio_call("/api/video", {key: arguments.get(key) for key in ("nome", "tamanho")})
    identifier = validated_id(arguments.get("id"))
    path = f"/api/video/{identifier}"
    if name == "enviar_parte":
        encoded, offset = arguments.get("dados"), arguments.get("posicao")
        if not isinstance(encoded, str) or len(encoded) > 700000 or type(offset) is not int or offset < 0:
            raise ValueError("Parte de vídeo inválida.")
        try:
            chunk = base64.b64decode(encoded, validate=True)
        except binascii.Error as error:
            raise ValueError("Parte de vídeo inválida.") from error
        return studio_call(path, chunk=chunk, offset=offset)
    status = studio_call(path)
    if status.get("edicao") == "concluido":
        status["revisao"] = review({"id": identifier}).get("structuredContent")
    return status


def dispatch(method, params):
    if method == "server/discover":
        return {"supportedVersions": list(PROTOCOLS),
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": SERVER_INFO}
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {"protocolVersion": requested if requested in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": SERVER_INFO}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{
            "name": NAME,
            "description": "Abre o editor interativo do Corte Pronto. Sem ID, abre a edição concluída mais recente.",
            "inputSchema": {"type": "object", "properties": {"id": ID_SCHEMA},
                            "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"resourceUri": URI}},
        }, {
            "name": EXPORT,
            "description": "Coloca uma nova montagem na fila privada de exportação.",
            "inputSchema": {"type": "object", "properties": {
                "id": ID_SCHEMA, "plano": {"type": "object"},
            }, "required": ["id", "plano"], "additionalProperties": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": STATUS,
            "description": "Informe o estado de uma nova montagem.",
            "inputSchema": {"type": "object", "properties": {
                "id": ID_SCHEMA, "versao": ID_SCHEMA,
            }, "required": ["id", "versao"], "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        },
            app_tool("iniciar_envio", "Cria um envio privado.",
                     {"nome": {"type": "string"}, "tamanho": {"type": "integer"}}, ["nome", "tamanho"]),
            app_tool("enviar_parte", "Recebe uma parte de um vídeo privado.",
                     {"id": ID_SCHEMA, "posicao": {"type": "integer"},
                      "dados": {"type": "string", "maxLength": 700000}}, ["id", "posicao", "dados"]),
            app_tool("status_envio", "Consulta o progresso de um envio ou edição.",
                     {"id": ID_SCHEMA}, ["id"], read_only=True),
        ]}
    if method == "resources/list":
        return {"resources": [{"uri": URI, "name": "Revisão do Corte Pronto", "mimeType": MIME}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read" and params.get("uri") == URI:
        return {"contents": [{"uri": URI, "mimeType": MIME, "text": editor_html(), "_meta": {
            "ui": {"csp": {"resourceDomains": [ORIGIN]}}
        }}]}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments", {})
        try:
            if name == NAME:
                return review(arguments)
            if name in ("iniciar_envio", "enviar_parte", "status_envio"):
                return {**text_result("Envio privado"), "structuredContent": upload_tool(name, arguments)}
            if name in (EXPORT, STATUS):
                identifier = validated_id(arguments.get("id"))
                route = f"/api/video/{identifier}/montagens"
                if name == EXPORT:
                    plan = arguments.get("plano")
                    if not isinstance(plan, dict):
                        raise ValueError("Montagem inválida.")
                    result = studio_call(route, plan)
                else:
                    version = validated_id(arguments.get("versao"))
                    result = studio_call(f"{route}/{version}")
                    if result.get("estado") == "concluido":
                        base = f"/montagens/{identifier}/{version}"
                        result.update({"mp4": media_url(ORIGIN, f"{base}/video-editado.mp4"),
                                       "thumbnail": media_url(ORIGIN, f"{base}/thumbnail.jpg")})
                return {**text_result(result["estado"]), "structuredContent": result}
        except ValueError as error:
            return {**text_result(str(error)), "isError": True}
    raise KeyError(method)


def rpc_response(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "Requisição MCP inválida."}}
    if "id" not in request:
        return None
    try:
        response = {"result": dispatch(request["method"], request.get("params", {}))}
    except (KeyError, ValueError, TypeError):
        response = {"error": {"code": -32602, "message": "Requisição MCP inválida."}}
    return {"jsonrpc": "2.0", "id": request.get("id"), **response}


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            response = rpc_response(json.loads(line))
        except ValueError:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "JSON inválido."}}
        if response is not None:
            print(json.dumps(response), flush=True)
