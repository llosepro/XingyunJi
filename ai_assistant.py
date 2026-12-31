r"""
AI 助手 — 整合版（本地聊天 + 联网搜索 + 自主判断）
=====================================================
每次提问，模型先自己判断要不要联网，需要才搜，不需要就直接答。

用法：
  python ai_assistant.py
"""

import json
import urllib.request
import urllib.parse
import re

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "deepseek-r1:7b"


# 早期命令行助手的本机模型调用。
def call_ollama(prompt: str) -> str:
    """调用本地模型"""
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({"model": MODEL, "prompt": prompt, "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    resp = urllib.request.urlopen(req, timeout=120)
    return json.loads(resp.read())["response"]


# 从网络获取补充资料，交给后续回答流程。
def web_search(query: str, max_results: int = 5) -> str:
    """爬 Bing 搜索"""
    url = "https://cn.bing.com/search?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    })
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        html = resp.read().decode("utf-8", errors="ignore")
        blocks = re.findall(r'<li class="b_algo">(.*?)</li>', html, re.S)
        if not blocks:
            return "（没有搜到相关结果）"
        lines = []
        for i, block in enumerate(blocks[:max_results], 1):
            title_m = re.search(r'<h2><a[^>]*>(.*?)</a></h2>', block, re.S)
            title = re.sub(r'<[^>]+>', '', title_m.group(1)) if title_m else "无标题"
            snippet_m = re.search(r'<p[^>]*>(.*?)</p>', block, re.S)
            snippet = re.sub(r'<[^>]+>', '', snippet_m.group(1)) if snippet_m else ""
            lines.append(f"[{i}] {title}\n    {snippet}")
        return "\n\n".join(lines)
    except Exception as e:
        return f"搜索出错: {e}"


# 通过问题里的提示词判断是否需要检索外部信息。
def need_search(question: str) -> bool:
    """让模型判断这个问题是否需要联网搜索"""
    prompt = f"""判断下面这个问题是否需要联网搜索最新信息才能准确回答。

只回答 yes 或 no，不要说别的。

需要联网的情况：问最新新闻、今天天气、最近发布的东西、实时数据、当前事件等。
不需要联网的情况：常识、概念解释、数学题、写代码、聊天、历史等。

问题：{question}

回答（yes/no）："""
    result = call_ollama(prompt).strip().lower()
    return "yes" in result


if __name__ == "__main__":
    print("=" * 50)
    print("AI 助手（自主联网版）")
    print("模型会自己判断要不要联网搜索")
    print("输入问题，/exit 退出")
    print("=" * 50)

    while True:
        q = input("\n你: ").strip()
        if not q:
            continue
        if q.lower() == "/exit":
            break

        # 第一步：判断要不要联网
        print("🤔 判断中...")
        if need_search(q):
            print("🌐 需要联网搜索")
            search_result = web_search(q)
            prompt = f"""你是一个 AI 助手。下面是用户问题和搜索到的资料，请基于资料回答。
如果资料里没有答案，就说资料不足，不要编造。

【用户问题】
{q}

【搜索资料】
{search_result}

请回答："""
        else:
            print("📚 用自身知识回答")
            prompt = q

        # 第二步：生成回答
        print("💭 思考中...\n")
        answer = call_ollama(prompt)
        print(f"AI: {answer}")
