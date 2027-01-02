"""
DeepSeek R1 本地模型 + 联网搜索
================================
功能：本地 Ollama 模型自动判断是否需要联网搜索，
      需要时调用博查搜索 API，把结果喂给模型总结回答。

使用前先启动 Ollama。可选的博查密钥通过 CLI_BOCHA_API_KEY 或 BOCHA_API_KEY 提供。
"""

import proxy_server as core
import json
import sys
from local_settings import secret

# ============ 配置 ============
MODEL = "deepseek-r1:7b"
BOCHA_API_KEY = secret("CLI_BOCHA_API_KEY") or secret("BOCHA_API_KEY")


# 复用主项目的网页搜索，并传入此脚本的配置。
def web_search(query: str, max_results: int = 5) -> str:
    return core.web_search(query, max_results, api_key=BOCHA_API_KEY)


# 从本机模型的完整 JSON 响应中取出回答。
def ask_local(prompt: str) -> str:
    raw = core.ollama_generate(prompt, timeout=120, model=MODEL)
    return json.loads(raw).get("response", "")


# 把检索到的网页片段与用户问题一起交给本地模型。
def ask_with_search(question: str) -> str:
    """
    联网问答流程：
    1. 把问题 + 搜索结果一起给模型
    2. 模型基于搜索结果回答
    """
    print(f"🔍 正在搜索: {question}")
    search_result = web_search(question)

    prompt = f"""你是一个有联网搜索能力的 AI 助手。
下面是用户的问题和搜索到的资料，请你基于搜索资料给出准确、简洁的回答。
如果搜索资料里没有答案，就说明资料不足，不要编造。

【用户问题】
{question}

【搜索资料】
{search_result}

请回答："""

    print("🤖 正在基于搜索结果思考...\n")
    answer = ask_local(prompt)
    return answer


# ============ 主程序 ============
if __name__ == "__main__":
    print("=" * 50)
    print("DeepSeek R1 联网搜索版")
    print("输入问题开始，输入 exit 退出")
    print("=" * 50)

    while True:
        q = input("\n你: ").strip()
        if not q:
            continue
        if q.lower() in ("exit", "quit"):
            print("再见！")
            break
        # 每次都联网搜索（简单直接版）
        result = ask_with_search(q)
        print(f"\nAI: {result}")
