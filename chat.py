r"""
DeepSeek 本地 + LongCat 云端 双模式聊天
=========================================
零依赖版本，只用 Python 内置库，不用装任何东西。

用法：
  python chat.py

命令：/cloud 切云端 | /local 切本地 | /exit 退出
"""

import json
import urllib.request
import urllib.error
from local_settings import secret

OLLAMA_URL = "http://localhost:11434/api/generate"
LONGCAT_URL = "https://api.longcat.chat/openai/v1/chat/completions"

LONGCAT_API_KEY = secret("LONGCAT_API_KEY")

mode = "local"
local_model = "deepseek-r1:7b"
cloud_model = "LongCat-2.5-Preview"


# 读取流式响应并处理增量内容，供命令行聊天使用。
def post_stream(url, headers, data):
    """发送 POST 请求，返回逐行迭代器"""
    req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"), headers=headers)
    resp = urllib.request.urlopen(req, timeout=120)
    for line in resp:
        yield line.decode("utf-8").strip()


# 调用本机 Ollama 模型回答。
def chat_local(prompt: str):
    """本地 Ollama 流式输出"""
    print("AI: ", end="", flush=True)
    for line in post_stream(OLLAMA_URL, {"Content-Type": "application/json"}, {
        "model": local_model,
        "prompt": prompt,
        "stream": True
    }):
        if line:
            try:
                data = json.loads(line)
                if data.get("response"):
                    print(data["response"], end="", flush=True)
            except:
                pass
    print()


# 使用云端对话接口发送问题。
def chat_cloud(prompt: str):
    """云端 LongCat 流式输出"""
    if not LONGCAT_API_KEY:
        print("请先设置 LONGCAT_API_KEY")
        return
    print("AI: ", end="", flush=True)
    try:
        for line in post_stream(LONGCAT_URL, {
            "Authorization": f"Bearer {LONGCAT_API_KEY}",
            "Content-Type": "application/json"
        }, {
            "model": cloud_model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True
        }):
            if line.startswith("data: ") and line != "data: [DONE]":
                try:
                    data = json.loads(line[6:])
                    delta = data["choices"][0]["delta"].get("content", "")
                    if delta:
                        print(delta, end="", flush=True)
                except:
                    pass
        print()
    except urllib.error.HTTPError as e:
        print(f"\nAPI 错误 {e.code}: {e.read().decode('utf-8')[:200]}")
    except Exception as e:
        print(f"\n出错: {e}")


if __name__ == "__main__":
    print("=" * 50)
    print(f"AI 聊天助手 (当前模式: {mode})")
    print("命令: /cloud 切云端 | /local 切本地 | /exit 退出")
    print("=" * 50)

    while True:
        q = input("\n你: ").strip()
        if not q:
            continue
        if q.lower() in ("/exit", "/quit"):
            print("再见！")
            break
        if q.lower() == "/cloud":
            mode = "cloud"
            print(f"→ 已切换到云端 LongCat")
            continue
        if q.lower() == "/local":
            mode = "local"
            print(f"→ 已切换到本地 DeepSeek")
            continue

        if mode == "local":
            chat_local(q)
        else:
            chat_cloud(q)
