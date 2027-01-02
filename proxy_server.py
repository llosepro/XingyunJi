"""星云纪共享逻辑。旧启动命令也使用 FastAPI 服务。"""
if __name__ == "__main__":
    from fastapi_server import main
    main()
    raise SystemExit

import json
import urllib.request
import re
import os
import rag
import reply_logic
from local_settings import bind_address, secret

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "deepseek-r1:7b"      # 深度推理：代码 / 报错 / 算法 / 难题，较慢
FAST_MODEL = "qwen2.5:3b"     # 日常快速：闲聊 / 知识库 / 联网摘要，可整体进显存

PORT = 8888
# 监听地址：0.0.0.0 允许同一局域网的手机/其他设备访问；Ollama(11434) 仍只在本机，不直接对外
HOST = bind_address()
CHAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat.html")


BOCHA_API_KEY = secret("BOCHA_API_KEY")
BOCHA_URL = "https://api.bochaai.com/v1/web-search"


# 非流式生成返回完整响应字节，供总结任务和旧接口解析。
def ollama_generate(prompt: str, timeout: int = 600, model: str = MODEL) -> bytes:
    """调用本地 Ollama /api/generate，返回其原始 JSON 字节（含 response 字段）"""
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"


# 检查缓存末尾是否可能是标签开头，防止标签被网络分包截断。
def _tag_tail_prefix(text: str, tag: str) -> int:
    """text 末尾最多有多少个字符恰好是 tag 的前缀（防止标签被分块切断后提前输出）。"""
    max_keep = min(len(text), len(tag) - 1)
    for n in range(max_keep, 0, -1):
        if tag.startswith(text[-n:]):
            return n
    return 0


# 用状态区分思考片段与正式答案，逐段输出类型和文本。
def split_think(pieces):
    """把模型增量按 <think>...</think> 拆成 (kind, text)。

    kind 为 "thinking"（推理链）或 "answer"（正式回答）。
    标签可能跨网络分块到达，用小缓冲匹配；没有 think 标签时全部视为 answer。
    """
    buffer = ""
    state = "answer"  # answer | think

    for piece in pieces:
        buffer += piece
        while buffer:
            if state == "answer":
                idx = buffer.find(_THINK_OPEN)
                if idx >= 0:
                    if idx > 0 and buffer[:idx].strip():
                        yield "answer", buffer[:idx]
                    buffer = buffer[idx + len(_THINK_OPEN):]
                    state = "think"
                    continue
                keep = _tag_tail_prefix(buffer, _THINK_OPEN)
                if keep and len(buffer) > keep:
                    yield "answer", buffer[:-keep]
                    buffer = buffer[-keep:]
                elif not keep:
                    yield "answer", buffer
                    buffer = ""
                break
            else:
                idx = buffer.find(_THINK_CLOSE)
                if idx >= 0:
                    if idx > 0:
                        yield "thinking", buffer[:idx]
                    buffer = buffer[idx + len(_THINK_CLOSE):]
                    state = "answer"
                    continue
                keep = _tag_tail_prefix(buffer, _THINK_CLOSE)
                if keep and len(buffer) > keep:
                    yield "thinking", buffer[:-keep]
                    buffer = buffer[-keep:]
                elif not keep:
                    yield "thinking", buffer
                    buffer = ""
                break

    if buffer:
        yield ("thinking" if state == "think" else "answer"), buffer


# 只有出现较明确的实时信息/行情类词语时才考虑联网。
# “现在 / 最近 / 今年”这类时间词在闲聊和学习问题里太常见，不再单独作为触发条件。
WEB_KEYWORDS = [
    "新闻", "最新消息", "热搜", "头条", "天气", "气温", "股价", "股票", "汇率",
    "比分", "赛程", "股市", "行情", "币价", "油价", "金价", "房价",
    "币圈", "加密货币", "比特币", "以太坊", "区块链", "btc", "eth",
]

# 问助手自身能力/身份，或纯问候，一律不联网
SELF_QUESTION_RE = re.compile(
    r"(你是谁|你叫什么|你的名字|你会什么|你能做什么|你会做什么|你有什么功能|你的能力|"
    r"介绍一下你自己|介绍下你自己|你是干嘛的|你是干什么的|你是什么模型)"
)
GREETING_RE = re.compile(
    r"^(你好|您好|hi|hello|嗨|哈喽|在吗|在不在|谢谢|感谢|多谢|再见|拜拜|晚安|早上好|晚上好)"
    r"[!！。.?？~\s]*$",
    re.IGNORECASE,
)


# 强制搜索直接联网；自动模式根据问题类型和实时信息关键词判断。
def need_web_search(mode: str, question: str) -> bool:
    """search 强制联网；auto 仅在明确需要实时信息、且不是自身/问候类问题时联网。"""
    if mode == "search":
        return True
    if mode != "auto" or not question:
        return False
    q = question.strip()
    if SELF_QUESTION_RE.search(q) or GREETING_RE.match(q):
        return False
    low = q.lower()
    return any(kw in low for kw in WEB_KEYWORDS)


# ---- 自动深度路由：只在“高置信难题信号”下升级到 r1，其余默认快速模型 ----
# 代码块 / 典型代码结构
DEEP_CODE_RE = re.compile(
    r"```|#include\s*<|\bdef\s+\w+\s*\(|\bfunction\s+\w+\s*\(|System\.out\.print|"
    r"console\.log\(|\b(int|void|char|float|double|auto)\s+\w+\s*\([^)]*\)\s*\{",
    re.IGNORECASE,
)

# 较明确的报错 / 底层故障术语（命中即升级）
DEEP_ERROR_TERMS = [
    "段错误", "越界", "内存泄漏", "栈溢出", "空指针", "野指针", "悬空指针", "重复释放",
    "编译失败", "编译错误", "链接错误", "未定义引用", "无法解析的外部符号", "死锁",
    "死循环", "堆栈溢出", "内存溢出", "数组下标越界", "undefined reference", "segfault",
    "segmentation fault", "traceback", "exception", "nullpointer", "indexerror",
    "syntaxerror", "typeerror", "valueerror", "importerror", "modulenotfound",
    "cannot find symbol", "fatal error", "error:", "failed to compile",
]

# 解题 / 调试 / 算法推导意图（动作 + 学习对象，避免“是什么”这类定义题被误升级）
DEEP_INTENT_RE = re.compile(
    r"(写|实现|编写|开发|手写|优化|重构|调试|排查|做).{0,16}(代码|函数|程序|算法|接口|bug|错误|报错|脚本|贪吃蛇|游戏|网页|网站|计算器|管理系统|小游戏|爬虫|排序|链表|二分查找|模拟器)|"
    r"(用|使用).{0,4}(c\+\+|python|java|c语言|javascript|rust).{0,8}(实现|写|编写|开发)|"
    r"(这段|下面|如下|贴的|以上).{0,6}(代码|程序|函数|报错|异常|日志)|"
    r"(证明|推导|求解).{1,}|(计算(?!机)|分析).{0,18}(公式|方程|极限|导数|积分|概率|矩阵|复杂度|递归|算法|代码|性能|结果)|"
    r"(求导|求解|解方程|解这道题|解一下这道题|帮我解题|这(?:道)?题(?:我不会|怎么做|怎么解)|帮我(?:解|做)(?:一下)?这(?:道)?题)|"
    r"求.{0,8}(序列|方案数|概率|极限|导数|积分|方程|复杂度|通项|最优解)|"
    r"(时间|空间)?复杂度|状态转移|递推式|动态规划.{0,10}(题|实现|代码|求解|思路|方程)|"
    r"(贪心|回溯|分治|深度优先|广度优先).{0,8}(算法|实现|代码|题|求解)|"
    r"为什么.{0,20}(报错|崩溃|溢出|泄漏|死循环|超时|越界|失败|很慢|卡顿)|"
    r"(报错|异常|崩溃|闪退).{0,12}(怎么|如何|为什么|解决|原因|修|处理)|"
    r"深度思考|仔细(想|分析|推理)|一步步(推理|分析|推导)|用\s*r1|竞赛题|算法题",
    re.IGNORECASE,
)


_FOLLOW_UP = re.compile(
    r"(?:那|好[的吧]?|嗯)?[，, ]*(?:请|再|接着)?(?:继续(?:讲|说|写|推导|分析|一下|吧|讲解)?|"
    r"接着(?:说|讲|写)|然后呢|下一步呢?|为什么(?:呢)?|为啥|再来一个|换个(?:方法|思路|写法)|"
    r"详细(?:一点|点|说说|讲讲)|再说一遍|继续说下去|展开(?:讲讲|说说)?|没看懂|还是不懂|你确定吗|"
    r"这一步(?:为什么|怎么来的)|再解释一下|还是不行|接下来呢|再优化一下)[？?！!。~～\s]*"
)
_DEFINITION = re.compile(
    r"(?:请问|请|简单|给我|帮我)?(?:什么是|介绍(?:一下|下)?|讲讲|解释一下|说说|了解一下)"
    r"[^，。；,;？?\n]{1,26}[？?。]?|[^，。；,;？?\n]{1,22}(?:是什么|是什么意思|是啥|的定义)[？?。]?"
)
_AMBIGUOUS = re.compile(
    r"看一下|看看这个|如何|为什么|原因|哪里.{0,4}(?:错|问题)|不对|对不对|不工作|"
    r"怎么(?:做|写|改|弄|解决|实现|办|设计|优化)|这(?:道题|个题|段|个方案)|"
    r"实现|重构|设计|优化|分析|规划|排查|调试|比较|评估|可行|思路|方案|改一下|补全|"
    r"帮我|能不能|改成|换成|可不可以|算出|有问题|求助|解答|求证|算一下|算一算|[=∫∑√]|(?:calculate|debug|solve|implement)\b", re.I
)


# 识别代码、故障与推理信号，避免把普通概念提问一律升级为深度思考。
def detect_deep_reason(question: str):
    q = (question or "").strip()
    if DEEP_CODE_RE.search(q):
        return "code"
    if _DEFINITION.fullmatch(q) and not re.search(
            r"怎么|如何|为什么|推导|证明|排查|修复|实现|手写|分析|写出|给出|的时间复杂度|的空间复杂度", q):
        return None
    low = q.lower()
    if any(term in low for term in DEEP_ERROR_TERMS):
        return "error"
    if DEEP_INTENT_RE.search(q):
        return "reasoning"
    return None


# 把难度不明确的问题与最近两轮交给本地 Qwen，仅接受约定的分类标签。
def _classify(question, history):
    """仅对不明确的请求调用本机 Qwen，限制上下文、输出长度和等待时间。"""
    recent = [{"user": str(h.get("user") or "")[:220], "ai": str(h.get("ai") or "")[-260:]}
              for h in history[-2:]]
    payload = {
        "model": FAST_MODEL, "stream": False, "keep_alive": "30m",
        "system": ("你只做难度分类，不回答问题。根据最近对话判断最新请求。"
                   "需要编程实现、排错、数学推理、多步设计或延续上述任务输出 DEEP；"
                   "聊天、普通查问、概念介绍、简单翻译或总结输出 FAST。只输出一个标签。"),
        "prompt": json.dumps({"history": recent, "question": question[:900]}, ensure_ascii=False),
        "options": {"temperature": 0, "num_predict": 6},
    }
    req = urllib.request.Request(OLLAMA_URL, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=4) as response:
            label = json.load(response).get("response")
        return {"DEEP": MODEL, "FAST": FAST_MODEL}.get(str(label).strip().upper())
    except (OSError, ValueError, AttributeError):
        return None


# 优先读取单独的问题字段，并兼容旧版把历史拼入提示词的请求。
def _extract_current_question(data: dict) -> str:
    """优先用前端单独传的原始问题；只有组装后的 prompt 时，取最后一轮用户输入。"""
    q = str(data.get("question") or "").strip()
    if q:
        return q
    p = str(data.get("prompt") or "")
    if "用户：" in p:
        p = p.split("用户：")[-1]
        p = p.split("AI：")[0]
    return p.strip()


# 依次处理指定模型、手动模式、上下文追问和当前意图。返回 None 表示需要分类。
_FAST_ONLY = re.compile(
    r"(?:不要|不用|别)(?:用|开|开启)?\s*(?:深度思考|深度推理|(?:deepseek[- ]?)?r1)|"
    r"(?:用|只要)快速模型|只用\s*qwen", re.I
)


def allow_retry(data, model):
    """仅自动选中的轻量模型可以升级，保留手选模型和本轮禁用深度思考的要求。"""
    return (model == FAST_MODEL and str(data.get("model") or "").strip().lower() not in
            ("fast", "quick", "small", FAST_MODEL.lower())
            and not _FAST_ONLY.search(_extract_current_question(data)))


def route_by_rules(mode, data):
    """返回明确的模型，只有不确定的请求才交给分类器。"""
    pref = str(data.get("model") or "").strip()
    if pref in ("deep", "r1", "slow"):
        return MODEL
    if pref in ("fast", "quick", "small"):
        return FAST_MODEL
    if ":" in pref:
        return pref
    if mode == "local":
        return MODEL
    q = _extract_current_question(data)
    if _FAST_ONLY.search(q):
        return FAST_MODEL
    if re.search(r"深度思考|深度推理|用\s*r1|一步步(?:分析|推导|推理)", q, re.I):
        return MODEL
    if _FOLLOW_UP.fullmatch(q):
        for turn in reversed(data.get("history") or []):
            if reply_logic.preference_command(turn.get("user") or "") is not None:
                continue
            if turn.get("model") in (MODEL, FAST_MODEL):
                return turn["model"]
            if detect_deep_reason(turn.get("user") or ""):
                return MODEL
            if not _FOLLOW_UP.fullmatch(turn.get("user") or ""):
                break
        return FAST_MODEL
    # 例如“我不想写代码了”是闲聊，不能被“写代码”抢先匹配。
    if reply_logic.casual_style(q) and not re.search(r"帮我|写个|写一个|求解|解决|排查|修复|如何|实现|推导|证明", q):
        return FAST_MODEL
    if detect_deep_reason(q):
        return MODEL
    if (_DEFINITION.fullmatch(q) or GREETING_RE.match(q)
            or SELF_QUESTION_RE.search(q) or need_web_search(mode, q)
            or re.search(r"心情|情绪|日常闲聊|随便聊|翻译成|讲个笑话", q)):
        return FAST_MODEL
    if _AMBIGUOUS.search(q) or len(q) > 80:
        return None
    return FAST_MODEL


# 统一选择入口：先走本地规则，规则无法确定时再调用分类器。
def pick_model(mode: str, data: dict = None) -> str:
    data = data or {}
    return route_by_rules(mode, data) or resolve_ambiguous(data)


# 处理分类超时或标签无效的情况，部分追问沿用上一轮的深度模型。
def resolve_ambiguous(data):
    q = _extract_current_question(data)
    history = data.get("history") or []
    choice = _classify(q, history)
    if choice:
        return choice
    # 分类超时或格式异常时，指代上一轮的疑问仍可沿用深度模型。
    if history and history[-1].get("model") == MODEL and re.search(r"这|那|上面|刚才|还是|哪里", q):
        return MODEL
    return FAST_MODEL


# 把内部模型标识转成适合说明当前身份的文字。
def model_desc(name: str) -> str:
    if name == MODEL:
        return "deepseek-r1 深度推理模型（擅长代码、报错和算法，但较慢）"
    if name == FAST_MODEL:
        return "qwen2.5 轻量快速模型（日常问答与知识库）"
    return name


# 向搜索服务提交查询，将网页标题、摘要和链接整理成模型可用的资料。
def _bocha(query, max_results, api_key=None):
    """调用博查搜索 API"""
    if not (api_key or BOCHA_API_KEY):
        raise RuntimeError("未配置博查密钥")
    payload = json.dumps({
        "query": query,
        "freshness": "noLimit",
        "summary": True,
        "count": max_results
    }).encode("utf-8")
    req = urllib.request.Request(BOCHA_URL, data=payload, headers={
        "Authorization": f"Bearer {BOCHA_API_KEY if api_key is None else api_key}",
        "Content-Type": "application/json"
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
        if str(data.get("code", 200)) not in ("200", "0"):
            raise ValueError("搜索服务返回错误")
        results = data.get("data", {}).get("webPages", {}).get("value", [])
        return results
    except Exception as e:
        raise RuntimeError("博查搜索服务不可用") from e


def web_search(query: str, max_results: int = 5, *, api_key=None, structured=False, supplement=False):
    """流式聊天和旧接口共用检索顺序，保留旧接口的文本返回格式。"""
    import search_channels
    try:
        rows = search_channels.search(query, max_results, lambda q, n: _bocha(q, n, api_key),
                                      supplement=supplement)
    except RuntimeError:
        if structured:
            raise
        return "搜索渠道暂时不可用，无法核实"
    if structured:
        return rows
    lines = [f"[{n}] {r['name']}\n{r.get('summary') or r.get('snippet')}\n来源: {r['url']}"
             for n, r in enumerate(rows, 1)]
    return "\n\n".join(lines) or "（没有搜到相关结果）"
