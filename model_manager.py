"""Ollama 本机模型配置、硬件建议及运行统计。每轮使用独立的配置快照。"""
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import urllib.request

FILE = Path(__file__).resolve().parent / ".xingyun" / "models.json"
CONTEXTS = (0, 2048, 4096, 8192, 16384, 32768)
RESIDENCY = ("auto", "0s", "5m", "30m")
GIB = 1024**3


def hardware():
    cpu = platform.processor() or platform.machine()
    ram = free = None
    cards = []
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("rest", ctypes.c_uint64 * 5)]
        status = Status()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            ram, free = (round(v/GIB, 1) for v in (status.total, status.available))
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
            timeout=3, stderr=subprocess.DEVNULL, text=True, encoding="utf8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for row in out.splitlines():
            name, total, used = row.rsplit(",", 2)
            cards.append(dict(name=name.strip(), total=int(total), used=int(used)))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return dict(cpu=cpu, threads=os.cpu_count(), ram=ram, free=free, cards=cards)


def chat_url(url):
    # 仅对本机默认地址使用 IPv4，避免未监听 IPv6 时每轮等待连接回退。
    return url.replace("http://localhost:", "http://127.0.0.1:").rsplit("/", 1)[0] + "/chat"


def query(url, endpoint, payload=None):
    url = chat_url(url)
    req = urllib.request.Request(url.rsplit("/", 1)[0] + "/" + endpoint,
        data=json.dumps(payload).encode() if payload else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)


def catalog(url):
    rows = []
    for item in query(url, "tags")["models"]:
        name = item["name"]
        if re.search(r"embed|(?:^|/)(?:bge|nomic-embed|mxbai|all-minilm)|rerank|[-:]cloud\b", name, re.I) or item.get("remote_host"):
            continue
        details = item.get("details") or {}
        if "bert" in str(details.get("family", "")).lower():
            continue
        rows.append(dict(name=name, size=item.get("size") or 0, params=details.get("parameter_size", "")))
    return sorted(rows, key=lambda x: x["size"])


def recommend(hw, rows):
    # 用模型文件大小粗估，预留缓存和桌面显存。CPU 混合推理的速度需实测。
    if not rows:
        return None
    gpu = max((card["total"] for card in hw.get("cards", [])), default=0) / 1024
    budget = gpu * .72 if gpu else min(4, (hw.get("ram") or 8)*.3)
    fit = [r for r in rows if 0 < r["size"] <= budget*GIB]
    daily = [r for r in fit if not re.search(r"deepseek-r1|reason|thinking", r["name"], re.I)]
    pool = [r for r in rows if 0 < r["size"] <= max(budget, (hw.get("ram") or 0)*.45)*GIB]
    deep = [r for r in pool if re.search(r"deepseek-r1|reason|thinking", r["name"], re.I)]
    fast = (daily or fit or rows[:1])[-1]
    heavy = (deep or pool or [fast])[-1]
    return dict(fast=fast["name"], deep=heavy["name"], context=8192 if gpu >= 12 else 4096,
                keep="auto", mixed=heavy["size"] > budget*GIB, tight=not fit)


def config(core):
    default = dict(fast=core.FAST_MODEL, deep=core.MODEL, context=0, keep="auto")
    try:
        data = json.loads(FILE.read_text(encoding="utf8"))
        validate(data)
        return data
    except (OSError, ValueError, TypeError):
        return default


def validate(data):
    if (not isinstance(data, dict) or set(data) != {"fast", "deep", "context", "keep"}
            or type(data["context"]) is not int or data["context"] not in CONTEXTS
            or data["keep"] not in RESIDENCY or any(not isinstance(data[k], str)
            or not data[k] or len(data[k]) > 256 for k in ("fast", "deep"))):
        raise ValueError("模型设置格式不正确")


def save(url, data):
    validate(data)
    installed = {r["name"] for r in catalog(url)}
    for name in {data["fast"], data["deep"]}:
        if name not in installed:
            raise ValueError("请选择已安装的本地聊天模型")
        info = query(url, "show", {"model": name})
        caps = info.get("capabilities")
        if info.get("remote_host") or (caps is not None and "completion" not in caps):
            raise ValueError("此模型不支持本地对话")
        for key, limit in info.get("model_info", {}).items():
            if key.endswith(".context_length") and isinstance(limit, int) and data["context"] > limit:
                raise ValueError(f"{name} 的上下文上限为 {limit}")
    FILE.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=FILE.parent, delete=False, mode="w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False)
    try:
        os.replace(f.name, FILE)
    finally:
        Path(f.name).unlink(missing_ok=True)


def resolve(model, cfg, core):
    return {core.FAST_MODEL: cfg["fast"], core.MODEL: cfg["deep"]}.get(model, model)


def keep_alive(model, cfg):
    if cfg["keep"] != "auto":
        return cfg["keep"]
    return "5m" if model == cfg["fast"] else "1m"


def overview(core):
    hw = hardware()
    rows = catalog(core.OLLAMA_URL)
    running = [dict(name=m["name"], vram=m.get("size_vram"), context=m.get("context_length"))
               for m in query(core.OLLAMA_URL, "ps").get("models", [])]
    return dict(hardware=hw, installed=rows, running=running, settings=config(core),
                recommended=recommend(hw, rows))
