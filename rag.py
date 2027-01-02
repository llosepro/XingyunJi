r"""
RAG 知识库 — 让本地模型学习你的文档
=====================================

用法：
1. 把你的文档（.txt / .md / .py / .json）放到 knowledge\ 文件夹
2. 运行一次索引：
     python rag.py index
3. 之后聊天：
     python rag.py chat

原理：把文档切成小段 → 向量化 → 提问时先找最相关的段落 → 喂给模型回答
"""

import json
import os
import sys
import math
import re
import tempfile
import threading
from collections import Counter
from pathlib import Path
import urllib.request

OLLAMA_URL = "http://localhost:11434/api"
MODEL = "deepseek-r1:7b"
EMBED_MODEL = "nomic-embed-text"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "knowledge")
INDEX_FILE = os.path.join(BASE_DIR, "knowledge_index.json")


# 把输入文本发送给本机嵌入模型，得到用于语义比较的向量。
def ollama_embed(text: str) -> list:
    """调用 Ollama embedding 模型"""
    req = urllib.request.Request(
        f"{OLLAMA_URL}/embeddings",
        data=json.dumps({"model": EMBED_MODEL, "prompt": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        vector = json.load(resp)["embedding"]
    if not vector:
        raise ValueError("嵌入模型未返回向量")
    return vector


# 命令行问答使用的非流式模型调用。
def ollama_chat(prompt: str) -> str:
    """调用 Ollama 聊天"""
    req = urllib.request.Request(
        f"{OLLAMA_URL}/generate",
        data=json.dumps({"model": MODEL, "prompt": prompt, "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    resp = urllib.request.urlopen(req, timeout=300)
    return json.loads(resp.read())["response"]


# 用向量夹角的余弦值衡量两个文本的语义接近程度。
def cosine(a: list, b: list) -> float:
    """余弦相似度"""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0


# 按字符窗口分块，相邻块保留部分重叠以减少边界信息丢失。
def split_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list:
    """把长文本切成小块"""
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - overlap
    return chunks


# 小节较短时按标题分段，长篇文档保持原有窗口分块。
def documents():
    """短问答按 Markdown 小节检索；长篇原文保留原分块，复用已有向量。"""
    for path in sorted(Path(KNOWLEDGE_DIR).iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".md", ".txt", ".json", ".csv", ".py"):
            continue
        text = path.read_text(encoding="utf-8-sig")
        sections = re.split(r"(?m)(?=^## )", text)
        if (path.suffix == ".md" and len(sections) > 1
                and len(sections[0].strip().splitlines()) <= 1
                and all(len(section) <= 500 for section in sections[1:])):
            chunks = [section.strip() for section in sections[1:]]
        else:
            chunks = split_text(text)
        for i, chunk in enumerate(chunks):
            if len(chunk.strip()) >= 20:
                yield {"file": path.name, "chunk_id": i, "text": chunk}


# 用文件名和正文作为键，供重建时复用未改变的向量。
def read_vectors():
    if not os.path.exists(INDEX_FILE):
        return {}
    with open(INDEX_FILE, encoding="utf8") as f:
        return {(r["file"], r["text"]): r["embedding"] for r in json.load(f) if r.get("embedding")}


_build_lock = threading.Lock()


# 新索引完成并检查向量维度后才替换旧 JSON 文件。
def build_index():
    """只计算新增、修改的片段。完整生成后才替换旧文件。"""
    with _build_lock:
        rows = list(documents())
        if not rows:
            print("未找到知识文档，保留原索引")
            return
        vectors = read_vectors()
        for row in rows:
            key = row["file"], row["text"]
            row["embedding"] = vectors.get(key) or ollama_embed(row["text"])
        if len({len(r["embedding"]) for r in rows}) != 1:
            raise ValueError("向量维度不一致，未覆盖原索引")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=Path(INDEX_FILE).parent,
                                         delete=False) as tmp:
            name = tmp.name
            try:
                json.dump(rows, tmp, ensure_ascii=False)
            except Exception:
                tmp.close()
                os.unlink(name)
                raise
        try:
            os.replace(name, INDEX_FILE)
        finally:
            Path(name).unlink(missing_ok=True)
        print(f"索引完成，共 {len(rows)} 段")


# 提取英文标识符、数字和相邻汉字对，用于关键词匹配。
def terms(text):
    tokens = set()
    for word in re.findall(r"\d+\.\d+|[a-z0-9_]+(?:\+\+)?|[\u4e00-\u9fff]+", text.lower()):
        if word.isascii():
            tokens.add(word)
        else:
            tokens.update(word[i:i+2] for i in range(len(word)-1))
            tokens.update(set(word) & set("栈树堆图锁"))
    return tokens - {"什么", "怎么", "如何", "的是", "是什", "么是", "为什", "这个", "一下", "介绍", "的区", "区别"}


# 后台更新缺失向量，若失败仍可继续使用已有资料。
def _refresh():
    try:
        build_index()
    except Exception as exc:
        print(f"向量更新未完成，保留已有索引和关键词检索：{exc}")


# 合并关键词与余弦相似度的分数，按相关性返回前 top_k 个片段。
def query_terms_for(query):
    # 先断开提问套语，避免把“是多”“在哪”等跨词片段当作主题。
    text = re.sub(r"什么是|为什么|是什么|是多少|多少|在哪|哪个|有没有|怎样|介绍一下|请问|怎么|如何|"
                  r"帮我|讲讲|解释一下|请查一下|关于|的定义|学习一下|用知识库|查知识库|知识库里|知识库中",
                  " ", query)
    words = terms(text)
    for symbol in "栈树堆图锁":
        if not re.search(r"(?:^|[\s的和与及])" + symbol + r"(?:$|[\s的和与及？?。])", text):
            words.discard(symbol)
    return words


def search(query: str, top_k: int = 3) -> list:
    """关键词立即检索新内容，向量服务可用时追加语义匹配。"""
    if not query.strip() or top_k <= 0:
        return []
    rows = list(documents())
    if not rows:
        return []
    query_terms = query_terms_for(query)
    words = [terms(row["text"]) for row in rows]
    counts = Counter(t for section in words for t in section)
    weights = {t: math.log((len(rows)+1)/(counts[t]+1)) for t in query_terms if counts[t]}
    if not weights:
        return []
    try:
        vectors = read_vectors()
        qvec = ollama_embed(query)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        vectors, qvec = {}, []
    scored = []
    missing = False
    for row, tokens in zip(rows, words):
        title = terms(" ".join(line for line in row["text"].splitlines() if line.startswith("#")))
        # 先核实章节与问题有实质词汇交集，再用向量排序。纯正相似度不能证明命中。
        shared = query_terms & tokens
        if not shared or (len(shared) == 1 and len(query_terms) >= 4
                          and not shared & title and not any(t.isascii() for t in shared)):
            continue
        lexical = sum(w * (2 if t in title else 1) for t, w in weights.items() if t in tokens)
        lexical /= max(1, 2*sum(weights.values()))
        if lexical and not query_terms.intersection(title):
            lexical *= 0.85
        vec = vectors.get((row["file"], row["text"]))
        missing |= not vec
        semantic = cosine(qvec, vec) if vec and len(vec) == len(qvec) else 0
        score = lexical + 0.35 * semantic
        if score > 0:
            scored.append((score, row))
    if qvec and missing and not _build_lock.locked():
        threading.Thread(target=_refresh, daemon=True, name="knowledge-index").start()
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


# 命令行循环读取问题，把检索片段加入提示词后交给模型。
def chat():
    """带知识库的聊天"""
    print("=" * 50)
    print("RAG 知识库聊天")
    print(f"知识目录: {KNOWLEDGE_DIR}")
    print("输入问题，/exit 退出")
    print("=" * 50)

    while True:
        q = input("\n你: ").strip()
        if not q:
            continue
        if q.lower() == "/exit":
            break

        # 搜索相关段落
        results = search(q)
        if results:
            context = "\n\n".join([
                f"【来自 {item['file']}】\n{item['text']}"
                for score, item in results
            ])
            print(f"\n📚 找到 {len(results)} 段相关资料")
            prompt = f"""你是一个有知识库的 AI 助手。请根据下面提供的资料回答用户问题。
如果资料里没有答案，就说明资料不足，不要编造。

【参考资料】
{context}

【用户问题】
{q}

请回答："""
        else:
            print("\n📚 没有找到相关资料，用模型自身知识回答")
            prompt = q

        answer = ollama_chat(prompt)
        print(f"\nAI: {answer}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法:")
        print("  python rag.py index   # 建立/更新索引")
        print("  python rag.py chat    # 开始聊天")
        sys.exit(0)

    cmd = sys.argv[1]
    if cmd == "index":
        build_index()
    elif cmd == "chat":
        chat()
    else:
        print(f"未知命令: {cmd}")
