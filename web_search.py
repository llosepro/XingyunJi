r"""
DeepSeek 联网搜索版（零 API Key）
===================================
直接爬 Bing 搜索结果，不需要任何 API key。

用法：
  python web_search.py
"""

import json
import urllib.request
import urllib.parse
import re

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "deepseek-r1:7b"


# 根据问题检索网页资料。
def web_search(query: str, max_results: int = 5) -> str:
    """爬 Bing 搜索结果"""
    url = "https://cn.bing.com/search?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    })
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        html = resp.read().decode("utf-8", errors="ignore")

        # 提取结果块
        blocks = re.findall(r'<li class="b_algo">(.*?)</li>', html, re.S)
        if not blocks:
            return "（没有搜到相关结果）"

        lines = []
        for i, block in enumerate(blocks[:max_results], 1):
            title_m = re.search(r'<h2><a[^>]*>(.*?)</a></h2>', block, re.S)
            title = re.sub(r'<[^>]+>', '', title_m.group(1)) if title_m else "无标题"

            # 提取摘要
            snippet_m = re.search(r'<p[^>]*>(.*?)</p>', block, re.S)
            snippet = re.sub(r'<[^>]+>', '', snippet_m.group(1)) if snippet_m else ""

            # 提取链接
            link_m = re.search(r'<h2><a[^>]*href="([^"]+)"', block)
            link = link_m.group(1) if link_m else ""

            lines.append(f"[{i}] {title}\n    {snippet}\n    来源: {link}")
        return "\n\n".join(lines)
    except Exception as e:
        return f"搜索出错: {e}"


# 调用模型生成回答，供这个独立脚本使用。
def ask_model(prompt: str) -> str:
    """调用本地模型"""
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({"model": MODEL, "prompt": prompt, "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    resp = urllib.request.urlopen(req, timeout=120)
    return json.loads(resp.read())["response"]


if __name__ == "__main__":
    print("=" * 50)
    print("DeepSeek 联网搜索版（零 Key）")
    print("直接爬 Bing，不需要任何 API Key")
    print("输入问题，/exit 退出")
    print("=" * 50)

    while True:
        q = input("\n你: ").strip()
        if not q:
            continue
        if q.lower() == "/exit":
            break

        print(f"\n🔍 搜索: {q}")
        search_result = web_search(q)

        prompt = f"""你是一个有联网搜索能力的 AI 助手。
下面是用户的问题和搜索到的资料，请基于资料给出准确回答。
如果资料里没有答案，就说明资料不足，不要编造。

【用户问题】
{q}

【搜索资料】
{search_result}

请回答："""

        print("🤖 思考中...\n")
        answer = ask_model(prompt)
        print(f"AI: {answer}")
