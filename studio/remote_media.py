"""Time-limited media links for an authenticated remote MCP service."""

import hmac
import os
import time
from urllib.parse import urlencode


TOKEN = os.environ.get("CORTE_MCP_TOKEN", "")
LIFETIME = 7200


def signature(path, expires):
    key = hmac.digest(TOKEN.encode(), b"corte-pronto:media:v1", "sha256")
    return hmac.digest(key, f"{expires}\n{path}".encode(), "sha256").hex()


def media_url(origin, path):
    if not TOKEN:
        return origin + path
    expires = int(time.time()) + LIFETIME
    return f"{origin}{path}?{urlencode({'exp': expires, 'sig': signature(path, expires)})}"


def media_allowed(path, query):
    try:
        expiration, = query["exp"]
        supplied, = query["sig"]
        expires = int(expiration)
    except (KeyError, ValueError):
        return False
    now = time.time()
    return bool(len(TOKEN) >= 32 and now < expires <= now + LIFETIME and
                supplied.isascii() and hmac.compare_digest(supplied, signature(path, expires)))
