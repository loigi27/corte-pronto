"""Authenticated MCP over HTTP. The video worker only listens on loopback."""

import hmac
from http.server import ThreadingHTTPServer
import json
import os
from threading import Thread
from urllib.parse import parse_qs, urlsplit

# Set the actual deployed origin before loading the app resource and download URLs.
if os.environ.get("RENDER_EXTERNAL_URL"):
    os.environ.setdefault("CORTE_STUDIO_ORIGIN", os.environ["RENDER_EXTERNAL_URL"])

from editor import run_queue
from mcp_server import rpc_response
from remote_media import TOKEN, media_allowed
from server import EDIT_OUTPUT, JOBS, OUTPUT_ROUTE, Handler


class RemoteHandler(Handler):
    def log_request(self, code="-", size="-"):
        self.log_message("%s %s %s", self.command, urlsplit(self.path).path, code)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/healthz":
            self.reply(200, {"ok": True, "mcp_configurado": len(TOKEN) >= 32})
        elif url.path == "/mcp":
            if self.authorized():
                self.reply(405, {"erro": "Use POST para MCP."})
        elif OUTPUT_ROUTE.fullmatch(url.path) or EDIT_OUTPUT.fullmatch(url.path):
            if media_allowed(url.path, parse_qs(url.query)):
                super().do_GET()
            else:
                self.reply(403, {"erro": "Link de mídia inválido ou vencido."})
        else:
            self.reply(404, {"erro": "Endereço indisponível."})

    def authorized(self):
        if len(TOKEN) < 32 or not TOKEN.isascii():
            self.reply(503, {"erro": "Configure a chave MCP no ambiente do servidor."})
            return False
        authorization = self.headers.get("Authorization", "")
        if authorization.isascii() and hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Bearer realm="Corte Pronto"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_POST(self):
        self.close_connection = True
        if self.path != "/mcp":
            self.reply(404, {"erro": "Endereço indisponível."})
            return
        if not self.authorized():
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 800000:
                self.reply(413, {"erro": "Mensagem MCP fora do limite."})
                return
            result = rpc_response(json.loads(self.rfile.read(size)))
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
