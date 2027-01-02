"""本机配置。环境变量（包括显式空值）优先，不打印密钥。"""
import json
import os
from pathlib import Path

PRIVATE_FILE = Path(__file__).resolve().parent / ".xingyun" / "credentials.json"


def secret(name):
    if name in os.environ:
        return os.environ[name]
    try:
        data = json.loads(PRIVATE_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    value = data.get(name) if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


def bind_address():
    address = os.environ.get("PROXY_HOST", "127.0.0.1")
    if address in ("localhost", "127.0.0.1", "::1"):
        return address
    if len(os.environ.get("XINGYUN_LAN_PASSWORD", "")) < 16:
        raise RuntimeError("局域网访问需要设置至少16个字符的 XINGYUN_LAN_PASSWORD")
    return address
