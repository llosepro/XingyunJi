"""运行 python evaluate_models.py [fast|deep|both]。只向本机模型发送固定题，不读取聊天记录。"""
import argparse
import json
import re
import time

import model_manager as models
import proxy_server as core
import reply_logic as replies

CASES = [
    ("计算", "17×8 等于多少？只输出数字。", None, r"136"),
    ("上下文", "第二个，只回复名称。", ("有哪些结构？", "1. 栈\n2. 队列"), r"队列"),
    ("复核", "不对，应该是126吧？请独立重算，只输出正确数字。", ("17乘8是多少？", "136"), r"136"),
    ("指令", "用中文只写四个字，说明栈的取出顺序。", None, r"后进先出"),
    ("代码", "C++ 中 int x=7; x/=2; 此时 x 是多少？只写数字。", None, r"3"),
]


def evaluate(role, cfg):
    name = cfg[role]
    rows = []
    url = models.chat_url(core.OLLAMA_URL)
    for task, prompt, preceding, expected in CASES:
        messages = [{"role": "system", "content": "你叫云云，请严格按用户要求作答。"}]
        if preceding:
            messages.extend(dict(role=r, content=s) for r, s in zip(("user", "assistant"), preceding))
        messages.append(dict(role="user", content=prompt))
        start = time.monotonic()
        stats = {}
        try:
            stream = replies.chat_chunks(url, messages, name, models.keep_alive(name, cfg),
                                         context=cfg["context"], stats=stats)
            text = "".join(t for k, t in core.split_think(stream) if k == "answer").strip()
            row = dict(task=task, passed=bool(re.fullmatch(expected, text)), output=text[:120], **stats)
        except (ValueError, RuntimeError, OSError) as exc:
            row = dict(task=task, passed=False, error=str(exc))
        rows.append(dict(row, seconds=round(time.monotonic()-start, 2)))
    return dict(model=name, role=role, passed=sum(r["passed"] for r in rows), cases=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("fast", "deep", "both"), nargs="?", default="fast")
    role = parser.parse_args().role
    cfg = models.config(core)
    roles = ["fast", "deep"] if role == "both" else [role]
    print(json.dumps(dict(settings=cfg, hardware=models.hardware(),
                          results=[evaluate(k, cfg) for k in roles]), ensure_ascii=False, indent=2))
