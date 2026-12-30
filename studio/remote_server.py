"""Authenticated MCP over HTTP. The video worker only listens on loopback."""

import hmac
from http.server import ThreadingHTTPServer
import json
import os
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, urlsplit

# Set the actual deployed origin before loading the app resource and download URLs.
if os.environ.get("RENDER_EXTERNAL_URL"):
    os.environ.setdefault("CORTE_STUDIO_ORIGIN", os.environ["RENDER_EXTERNAL_URL"])

from editor import run_queue
from mcp_server import EXPORT, NAME, STATUS, rpc_response
from remote_media import TOKEN, media_allowed
from server import EDIT_OUTPUT, JOBS, LIMIT, OUTPUT_ROUTE, Handler


PRIVATE_TOOLS = {EXPORT, STATUS, "enviar_parte", "status_envio"}
LIMITER = Lock()
SESSION_DURATION = 24 * 60 * 60


def session_signature(identifier, expires):
    key = hmac.digest(TOKEN.encode(), b"corte-pronto:upload-session:v1", "sha256")
    return hmac.digest(key, f"{identifier}\n{expires}".encode(), "sha256").hex()


def issue_session(identifier):
    expires = int(time.time()) + SESSION_DURATION
    return f"{expires}.{session_signature(identifier, expires)}"


def session_allowed(identifier, session):
    try:
        until, supplied = session.split(".", 1)
        expires = int(until)
    except (ValueError, AttributeError):
        return False
    now = time.time()
    return (isinstance(identifier, str) and supplied.isascii()
            and now < expires <= now + SESSION_DURATION
            and hmac.compare_digest(supplied, session_signature(identifier, expires)))


def tool_result(request, result):
    return {"jsonrpc": "2.0", "id": request.get("id"), "result": result}


def tool_error(request, message):
    return tool_result(request, {"isError": True, "content": [{"type": "text", "text": message}]})


def open_session_request(request):
    if not isinstance(request, dict):
        return rpc_response(request)
    method = request.get("method")
    if method == "tools/list":
        response = rpc_response(request)
        if response and "result" in response:
            for tool in response["result"]["tools"]:
                schema = tool["inputSchema"]
                if tool["name"] == NAME:
                    schema.pop("properties", None)
                if tool["name"] in PRIVATE_TOOLS:
                    schema["properties"]["sessao"] = {"type": "string"}
                    schema["required"].append("sessao")
        return response
    if method != "tools/call":
        return rpc_response(request)
    if request.get("jsonrpc") != "2.0" or "id" not in request:
        return rpc_response(request)
    params = request.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("arguments", {}), dict):
        return tool_error(request, "Envio inválido.")
    name, args = params.get("name"), params.get("arguments", {})
    if name == NAME:
        return tool_result(request, {
            "content": [{"type": "text", "text": "Editor do Corte Pronto. Envie um vídeo neste painel."}],
            "structuredContent": {"novo_envio": True},
        })
    if name in PRIVATE_TOOLS and not session_allowed(args.get("id"), args.get("sessao")):
        return tool_error(request, "Este vídeo pertence a outra sessão ou a sessão expirou.")
    if name == "iniciar_envio":
        with LIMITER:
            uploads = list(JOBS.glob("*/envio.json"))
            reserved = sum(json.loads(path.read_text(encoding="utf-8"))["tamanho"] for path in uploads)
            requested = args.get("tamanho")
            if type(requested) is not int or requested <= 0 or requested > LIMIT:
                return tool_error(request, "Escolha um vídeo de até 5 GB.")
            if len(uploads) >= 12 or reserved + requested > LIMIT:
                return tool_error(request, "O serviço de teste atingiu a capacidade de envio.")
            response = rpc_response(request)
            data = response.get("result", {}).get("structuredContent", {})
            if "id" in data:
                data["sessao"] = issue_session(data["id"])
            return response
    return rpc_response(request)


class RemoteHandler(Handler):
    def log_request(self, code="-", size="-"):
        self.log_message("%s %s %s", self.command, urlsplit(self.path).path, code)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/healthz":
            self.reply(200, {"ok": True, "sessao_automatica": len(TOKEN) >= 32})
        elif url.path == "/mcp":
            self.reply(405, {"erro": "Use POST para MCP."})
        elif OUTPUT_ROUTE.fullmatch(url.path) or EDIT_OUTPUT.fullmatch(url.path):
            if media_allowed(url.path, parse_qs(url.query)):
                super().do_GET()
            else:
                self.reply(403, {"erro": "Link de mídia inválido ou vencido."})
        else:
            self.reply(404, {"erro": "Endereço indisponível."})

    def do_POST(self):
        self.close_connection = True
        if self.path != "/mcp":
            self.reply(404, {"erro": "Endereço indisponível."})
            return
        if len(TOKEN) < 32 or not TOKEN.isascii():
            self.reply(503, {"erro": "O servidor de sessão ainda não está configurado."})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 800000:
                self.reply(413, {"erro": "Mensagem MCP fora do limite."})
                return
            result = open_session_request(json.loads(self.rfile.read(size)))
        except (ValueError, UnicodeDecodeError):
            self.reply(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32700, "message": "JSON inválido."}})
            return
        if result is None:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.reply(200, result)

    def do_PUT(self):
        self.reply(405, {"erro": "Use POST em /mcp."})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    local_port = int(os.environ.get("CORTE_STUDIO_PORT", "3000"))
    JOBS.mkdir(mode=0o700, parents=True, exist_ok=True)
    worker = ThreadingHTTPServer(("127.0.0.1", local_port), Handler)
    remote = ThreadingHTTPServer(("0.0.0.0", port), RemoteHandler)
    Thread(target=worker.serve_forever, daemon=True).start()
    Thread(target=run_queue, args=(JOBS,), daemon=True).start()
    remote.serve_forever()
