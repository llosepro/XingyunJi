"""HTTP 访问范围与按需依赖检查。不会启动模型、联网搜索或写数据库。"""
import base64
import math
import os
from secrets import compare_digest

from starlette.requests import Request
from starlette.responses import JSONResponse

import model_manager

LOCAL = {"127.0.0.1", "::1", "localhost"}


class AccessGuard:
    """原生 ASGI 中间件，直接转交流式响应。局域网仅供同一用户的受信设备。"""
    def __init__(self, app, host):
        self.app = app
        self.lan = host not in LOCAL
        self.password = os.environ.get("XINGYUN_LAN_PASSWORD", "") if self.lan else ""

    def check(self, request):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return 403
        if request.headers.get("sec-fetch-site") == "cross-site":
            return 403
        local = request.client and request.client.host in ("127.0.0.1", "::1")
        if local and request.url.hostname in LOCAL:
            return 200
        if not self.lan or len(self.password) < 16 or request.url.hostname in LOCAL:
            return 403
        expected = b"Basic " + base64.b64encode(("xingyun:" + self.password).encode())
        supplied = request.headers.get("authorization", "").encode("latin1")
        return 200 if compare_digest(supplied, expected) else 401

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        status = self.check(Request(scope))
        if status == 200:
            return await self.app(scope, receive, send)
        headers = {"WWW-Authenticate": 'Basic realm="XingyunJi", charset="UTF-8"'} if status == 401 else {}
        response = JSONResponse({"detail": "需要局域网登录" if status == 401 else "请从本机或已授权的同源页面访问"},
                                status_code=status, headers=headers)
        await response(scope, receive, send)


def dependencies(core, db):
    checks = {}
    try:
        checks["mysql"] = bool(db and db.ping())
    except Exception:
        checks["mysql"] = False
    cfg = model_manager.config(core)
    try:
        names = {m["name"] for m in model_manager.query(core.OLLAMA_URL, "tags")["models"]}
        checks["ollama"] = True
    except (OSError, ValueError, KeyError, TypeError):
        names = set()
        checks["ollama"] = False
    for role, name in (("fast", cfg["fast"]), ("deep", cfg["deep"]), ("embedding", core.rag.EMBED_MODEL)):
        checks[role] = name in names or name + ":latest" in names
    total = matched = 0
    try:
        rows = list(core.rag.documents())
        total = len(rows)
        vectors = core.rag.read_vectors()
        sizes = set()
        for row in rows:
            v = vectors.get((row["file"], row["text"]))
            if isinstance(v, list) and v and all(isinstance(x, (float, int)) and math.isfinite(x) for x in v):
                sizes.add(len(v))
                matched += 1
        checks["index"] = bool(total and matched == total and len(sizes) == 1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        checks["index"] = False
    return {"ready": all(checks.values()), "checks": checks, "chunks": total, "indexed": matched}
