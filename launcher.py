"""星云纪 Windows 启停管理。只持有自己创建的子进程句柄，不按进程名杀进程。"""
import json
import msvcrt
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
RUN = ROOT / ".xingyun"
LOG = RUN / "startup.log"
STOP = RUN / "stop"
READY = RUN / "ready"
LOCK = RUN / "watchdog.lock"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
URL = "http://127.0.0.1:8888/"
TAGS = "http://127.0.0.1:11434/api/tags"


def log(message):
    print(time.strftime("[%H:%M:%S]"), message, flush=True)


def acquire():
    f = LOCK.open("a+b")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def running():
    lock = acquire()
    if lock is None:
        return True
    lock.close()
    return False


def online(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=.4):
            return True
    except OSError:
        return False


def query(url):
    try:
        with HTTP.open(url, timeout=2) as response:
            obj = json.load(response)
            return obj if isinstance(obj, dict) else {}
    except (ValueError, OSError):
        return {}


def healthy():
    data = query(URL + "api/health")
    return data.get("service") == "xingyunji" and data.get("ok") is True


def models():
    entries = query(TAGS).get("models")
    if isinstance(entries, list):
        return {m.get("name") for m in entries if isinstance(m, dict)}
    return None


def check():
    import proxy_server as core
    if core.PORT != 8888:
        raise RuntimeError("请同步启动器和后端的端口配置")
    names = models()
    if names is None:
        raise RuntimeError("无法读取 Ollama 模型列表，请检查 11434 端口")
    import model_manager
    cfg = model_manager.config(core)
    for label, model in (("日常", cfg["fast"]), ("深度思考", cfg["deep"]),
                         ("知识库", core.rag.EMBED_MODEL)):
        found = model in names or model + ":latest" in names
        log(f"{label}模型 {model} " + ("已安装" if found else "缺失，请检查模型目录"))
    if cfg["fast"] not in names:
        log("日常模型不可用，请打开网页中的模型管理选择已安装的模型")
    try:
        import db
        if not db.ping():
            raise RuntimeError()
        log("MySQL 连接正常")
    except Exception as exc:
        log(f"警告：MySQL 不可用（{type(exc).__name__}），聊天记录和偏好可能无法保存")


def worker():
    # 守护程序关闭管道后，Uvicorn 停止接收请求并等待已开始的回复完成。
    import uvicorn
    import fastapi_server as api
    server = uvicorn.Server(uvicorn.Config(api.app, host=api.HOST, port=api.PORT,
                                           access_log=False, proxy_headers=False))
    def monitor():
        sys.stdin.buffer.read(1)
        server.should_exit = True
    threading.Thread(target=monitor, daemon=True).start()
    server.run()


def supervise():
    lock = acquire()
    if lock is None:
        return 0
    ollama = backend = None
    try:
        READY.unlink(missing_ok=True)
        if STOP.exists():
            return 0
        if online(8888):
            raise RuntimeError("8888 已被占用，未接管其他服务")
        if online(11434):
            log("复用现有 Ollama，关闭时会保留")
        else:
            env = dict(os.environ, OLLAMA_MODELS=str(ROOT / "models"),
                       OLLAMA_HOST="127.0.0.1:11434")
            log("正在启动本项目 Ollama")
            ollama = subprocess.Popen([ROOT / "app" / "ollama.exe", "serve"], env=env)
            deadline = time.monotonic() + 60
            while models() is None:
                if STOP.exists():
                    return 0
                if ollama.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Ollama 启动失败或超时")
                time.sleep(.4)
        check()
        failures = 0
        while not STOP.exists():
            started = time.monotonic()
            backend = subprocess.Popen([sys.executable, "-u", __file__, "worker"],
                                       stdin=subprocess.PIPE)
            while backend.poll() is None and not STOP.exists():
                if not READY.exists() and healthy():
                    log("星云纪服务已就绪")
                    READY.touch()
                time.sleep(.4)
            READY.unlink(missing_ok=True)
            backend.stdin.close()
            if STOP.exists():
                log("等待当前请求完成")
                backend.wait()
                break
            failures = 1 if time.monotonic() - started > 120 else failures + 1
            log(f"后端退出，返回码 {backend.returncode}，连续失败 {failures}/5")
            if failures >= 5 or online(8888):
                raise RuntimeError("停止重试，请检查后端日志和端口占用")
            time.sleep(3)
        return 0
    finally:
        READY.unlink(missing_ok=True)
        if backend and backend.poll() is None:
            backend.stdin.close()
            backend.wait()
        if ollama and ollama.poll() is None:
            ollama.terminate()
            ollama.wait(timeout=10)
        STOP.unlink(missing_ok=True)
        lock.close()


def start():
    for file in ("chat.html", "chat.css", "chat.app.js", "fastapi_server.py", "proxy_watchdog.bat",
                 "service_checks.py", "local_settings.py"):
        if not (ROOT / file).is_file():
            raise RuntimeError(f"项目缺少 {file}")
    if not running():
        if healthy():
            log("已存在独立启动的星云纪，本次不接管")
            check()
        elif online(8888):
            raise RuntimeError("8888 已被其他服务或旧版占用，请先关闭原服务")
        else:
            STOP.unlink(missing_ok=True)
            READY.unlink(missing_ok=True)
            if LOG.exists() and LOG.stat().st_size > 2_000_000:
                LOG.replace(RUN / "previous.log")
            log(f"正在启动，日志位于 {LOG}")
            with LOG.open("ab") as out:
                proc = subprocess.Popen(["cmd.exe", "/d", "/c", "proxy_watchdog.bat"],
                    stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            deadline = time.monotonic() + 100
            while not READY.exists():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    for line in LOG.read_bytes()[-4096:].decode("utf8", "replace").splitlines():
                        if "操作失败" in line:
                            print(line)
                    raise RuntimeError(f"启动未完成，请检查 {LOG}")
                time.sleep(.4)
            check()
    else:
        if STOP.exists():
            raise RuntimeError("正在关闭，当前回复完成后请再启动")
        log("守护程序已运行，无需重复启动")
        deadline = time.monotonic() + 90
        while running() and not READY.exists() and not STOP.exists() and time.monotonic() < deadline:
            time.sleep(.4)
        if not READY.exists() or STOP.exists():
            raise RuntimeError(f"服务未就绪，请检查 {LOG}")
        check()
    if not healthy():
        raise RuntimeError(f"后端尚未就绪，请检查 {LOG}")
    log("星云纪已就绪 " + URL)
    if not os.getenv("HASAHEI_NO_BROWSER"):
        webbrowser.open(URL)


def stop():
    if not running():
        if online(8888):
            raise RuntimeError("发现未受本项目管理的服务，未结束它。请在原窗口按 Ctrl+C")
        log("星云纪已停止")
        return
    STOP.touch()
    log("正在关闭星云纪，等待正在生成的回复完成")
    deadline = time.monotonic() + 90
    while running():
        if time.monotonic() >= deadline:
            raise RuntimeError("仍在等待回复完成，守护程序会继续关闭，请稍后确认")
        time.sleep(.3)
    if online(8888):
        raise RuntimeError("8888 仍在监听，请检查是否有其他服务占用")
    log("星云纪已关闭" + ("，保留独立运行的 Ollama" if online(11434) else ""))


if __name__ == "__main__":
    os.chdir(ROOT)
    RUN.mkdir(exist_ok=True)
    try:
        sys.exit({"start": start, "stop": stop, "watch": supervise, "worker": worker}[sys.argv[1]]())
    except Exception as exc:
        log(f"操作失败：{exc}")
        sys.exit(1)
