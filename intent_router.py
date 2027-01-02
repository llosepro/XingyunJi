"""星云纪意图判断。只选择现有能力，模型无权执行命令或直接向外发送历史。"""
import json
import re
import urllib.request
from dataclasses import dataclass

import dialog_context
import model_manager
import assistant_tools
import proxy_server as core
import reply_logic as replies


@dataclass(frozen=True)
class Plan:
    source: str  # direct / web / knowledge / clarify / clock / calculator / memory
    model: str
    query: str = ""


_NO_WEB = re.compile(r"(?:不要|不准|禁止|别|无需|不用|不需要|不能|不许|不)(?:再|去|进行|使用)?(?:联网|上网|搜|查网)|仅(?:用|查|看)本地|只(?:用|查|看)本地|离线回答")
_WEB = re.compile(r"(?:请|帮我|去|再)?联网(?:查|搜|看|核实|确认|一下|$)|上网查|上网搜|网上(?:查|搜)|搜索一下|帮我搜|搜搜看|查一下最新|查一查网上|^搜索")
_BARE = re.compile(r"(?=.*(?:联网|上网|搜|查))(?:云云[，, ]*)?(?:请|麻烦|再|帮我|你|给我|请你)*(?:去)?(?:联网|上网|网上)?(?:搜索|搜搜|搜|查询|查查|查)?(?:一下|下|看看|一下看看|一下试试|试试)?(?:吧|呗)?[。！!？? ]*")
_FOLLOW = re.compile(r"(?:那么|那|还有|再看|换成)?(.{1,24}?)(?:呢|怎么样)[？?。 ]*$")
_LIVE = re.compile(r"票价|买得到票|还有票|有余票|还开门|比赛结果|要带伞|下雨吗|(?:比特币|以太坊|虚拟币|加密货币|btc|eth|doge|xrp|sol).{0,10}(?:价格|涨|跌|多少钱|走势|动态)|天气|气温|新闻|头条|热搜|赛程|比分|股价|币价|金价|油价|汇率|行情|现价|实时|最新(?:消息|版本|动态)|"
                   r"(?:今天|今日|当前|最近|现在|近期|这几天|刚刚|最新).{0,28}(?:市场|币|股票|动静|动态|涨|跌|发生|价格|发布|版本|热点|消息|大事|多少钱|要带伞|下雨)", re.I)
_KNOW = re.compile(r"知识库|本地资料|指针|递归|二叉树|链表|数组|栈和队列|进程|线程|数据库|操作系统|三次握手|路由器|C\+\+|Python|MySQL|TCP|UDP|Git\b", re.I)
_PRIVATE = re.compile(r"密码|密钥|口令|验证码|身份证|手机号|我的(?:记忆|名字|住址|电话|账号)|"
                      r"api[_ -]?key|bearer\s|token\s*[:=]|[a-z]:\\|(?:\d{1,3}\.){3}\d{1,3}|"
                      r"\S+@\S+\.\S+|1[3-9]\d{9}|[a-z0-9_-]{28,}|\x60\x60\x60", re.I)
_BASIC = re.compile(r"^(?:请问|请|帮我)?(?:什么是|介绍一下|解释一下)|(?:是什么|怎么理解|什么意思)[？?。 ]*$")
# 模型仅生成一个字母，减少本地解码时间。后端将其转换为固定结构，拒绝自由文本。
_CHOICES = {
    "A": ("direct", False, False), "B": ("knowledge", False, False),
    "C": ("web", False, False), "D": ("direct", True, False),
    "E": ("knowledge", True, False), "F": ("web", True, False),
    "G": ("web", False, True), "H": ("web", True, True),
    "I": ("knowledge", False, True), "J": ("knowledge", True, True),
    "K": ("memory", False, True), "L": ("clock", False, False),
}


def classify(question, history):
    """只向本机 Qwen 提交有限上下文，超时或非法类别交给规则处理。"""
    recent = [{"user": str(t.get("user") or "")[:120], "ai": str(t.get("ai") or "")[:80]}
              for t in history[-3:]]
    cfg = model_manager.config(core)
    payload = {
        "model": cfg["fast"], "stream": False, "keep_alive": model_manager.keep_alive(cfg["fast"], cfg),
        "system": ("只分类最新问题，不回答。只选一个大写字母。"
                   "A闲聊或直接答，B查计算机教材，C联网查时效事实，D难题推理，"
                   "E教材加推理，F联网加推理。省略主题的追问：G承接上文联网，"
                   "H承接上文联网分析，I承接上文查教材，J承接上文查教材推理。"
                   "K回忆本次对话中用户提供的个人信息，L只查询本机当前日期或时间。"
                   "简单事实查询不需要推理。示例：今天有雨吗→C，门票还剩多少→C，"
                   "算法和数据结构的区别→B，帮我润色→A，证明数学定理→D。"),
        "prompt": json.dumps({"history": recent, "question": question[:800]}, ensure_ascii=False),
        "options": {"temperature": 0, "num_predict": 2},
    }
    req = urllib.request.Request(core.OLLAMA_URL, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            label = json.load(response)["response"]
        if isinstance(label, str) and label.strip() in _CHOICES:
            source, deep, follow = _CHOICES[label.strip()]
            return dict(source=source, deep=deep, follow=follow)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def _topic(history):
    """只取本任务最近的用户问题，跳过重复的搜索口令，不跨过隐私或离线边界。"""
    topic = ""
    for turn in history[-6:]:
        q = str(turn.get("user") or "").strip()
        if not q or _BARE.fullmatch(q):
            continue
        if dialog_context.challenge(q) or dialog_context.dry_reaction(q):
            continue
        if (_PRIVATE.search(q) or _MEMORY.search(q) or _NO_WEB.search(q) or len(q) > 150 or "\n" in q
                or replies.preference_command(q) or replies.casual_style(q)):
            topic = ""
        elif _KNOW.search(q) and not _LIVE.search(q):
            topic = q
        elif topic and _FOLLOW.fullmatch(q) and _LIVE.search(topic):
            topic = _query(q, topic)[:160]
        else:
            topic = q
    return topic


def _query(q, topic):
    if _BARE.fullmatch(q):
        return topic
    follow = _FOLLOW.fullmatch(q)
    if follow and topic:
        subject = follow[1]
        if re.search(r"币|以太坊|btc|eth|doge|sol|xrp", subject, re.I) and re.search(r"币|以太坊|市场|行情|btc|eth", topic, re.I):
            return subject + " 今日行情及最新动态"
        if "天气" in topic:
            if subject in ("明天", "后天"):
                return subject + re.sub("今天|今日|明天|后天", "", topic)
            day = re.search("今天|今日|明天|后天", topic)
            return subject + (day[0] if day else "") + "天气预报"
    return (topic + " " + q).strip() if topic else q


_CLOCK = re.compile(
    r"(?:云云[，, ]*)?(?:请问|告诉我|帮我看看|帮我查一下)?(?:现在|今天|当前|此刻|本机|北京时间|的|是|时间|日期|几月几号|几月几日|几号|几点钟?|几点几分|星期几|周几|多少|什么时间|什么日子|和|、|，|多少点|了|啊|呀|呢|[ ?？!！。])+"
)
_MEMORY = re.compile(r"你还记得我|还记得我|记不记得我|我(?:之前|刚才|刚刚|上次|上一条|以前|曾经)(?:和你|跟你|向你|给你)?(?:说|问|发|提|聊|讲|告诉)|"
                     r"(?:刚才|刚刚|上次|之前|上一条)我(?:问|说|提|发)|我叫(?:什么|啥)|"
                     r"回忆一下|(?:查看|查找|搜索|翻翻|查一下)(?:我的)?聊天记录|我的(?:名字|专业|爱好|偏好|生日)(?:是|叫|你|还|吗|[？?]|$)|我是谁")


def _local_tool(q, history=()):
    if _CLOCK.fullmatch(q) and re.search(r"几|时间|日期|多少点|什么日子", q):
        return "clock", q
    if _MEMORY.search(q) and not replies._VERBATIM.search(q) and not re.search("不要回忆|不要查记忆|不要查聊天记录", q):
        return "memory", q
    expr = assistant_tools.expression(q) or assistant_tools.follow_expression(q, history)
    if expr:
        return "calculator", expr
    return None


def plan(mode, data, question, style="", *, context=None):
    q = question.strip()
    history = dialog_context.window(data.get("history") or [], q)
    data = dict(data, history=history)
    context = context or dialog_context.analyze(q, history)
    model = core.route_by_rules(mode, data)
    ambiguous = model is None
    model = model or core.FAST_MODEL
    if mode != "rag":
        local = _local_tool(q, history)
        if local:
            return Plan(local[0], model, local[1])
    if mode in ("auto", "local") and context.kind and context.kind != "switch":
        if context.clarification:
            return Plan("clarify", model, context.clarification)
        if context.kind == "decline":
            return Plan("clarify", model, "好，那就先不讲了。")
        # 先核算上轮用户提供的算式，不从模型输出中拼接算式，也不把短反馈交给联网分类器。
        last = history[-1] if history else {}
        previous = last.get("user") or ""
        if (mode == "auto" and context.example and len(previous) < 100
                and not _PRIVATE.search(previous) and not re.search("不用知识库|不要查|别查", previous)):
            subject = re.sub(r"^(?:请|帮我|介绍一下|讲讲|什么是|解释一下|说说)+", "", previous).rstrip("？?。")
            if _KNOW.search(subject) or subject in ("栈", "队列", "图", "树"):
                return Plan("knowledge", model, subject)
        if context.kind in ("review", "reaction") and not re.search("意思|说什么|说啥|答非所问", q):
            expr = assistant_tools.recheck_expression(history, mismatch_only=context.kind == "reaction")
            if expr:
                return Plan("calculator", model, expr)
        if (context.kind in ("review", "continue", "select", "accept") and core.allow_retry(data, model)
                and (last.get("model") == core.MODEL or core.DEEP_CODE_RE.search(previous))):
            model = core.MODEL
        return Plan("direct", model)
    private = bool(_PRIVATE.search(q) or len(q) > 300 or "\n" in q)
    offline = bool(_NO_WEB.search(q) or _MEMORY.search(q))
    bare = bool(_BARE.fullmatch(q))
    explicit = mode == "search" or bare or bool(_WEB.search(q))
    topic = _topic(history)
    if (mode == "auto" and not explicit and not private and not offline and "天气" in topic
            and _FOLLOW.fullmatch(q) and _KNOW.search(q) and not _LIVE.search(q)):
        return Plan("knowledge", model, q)
    follow = bool(topic and (_FOLLOW.fullmatch(q) or bare))
    live = bool(_LIVE.search(q) or (follow and _LIVE.search(topic)))
    if mode == "rag" or re.search(r"查(?:一下)?(?:本地)?知识库|只用知识库", q):
        return Plan("knowledge", model, q)
    if mode != "search" and re.search(r"^(?:你能|你会|你可以|能否|可以)联网(?:搜索|查询)?[吗么？?。]*$", q):
        return Plan("direct", model)
    if private and explicit and not offline:
        return Plan("clarify", model, "请只提供要搜索的公开关键词，去掉私人信息、长文本和代码。")
    if offline or private or (mode not in ("auto", "search") and not explicit):
        return Plan("direct", model)
    if explicit and bare and not topic:
        return Plan("clarify", model, "云云要搜什么呢？给个主题就好。")
    if not explicit and (style or core.GREETING_RE.fullmatch(q) or core.SELF_QUESTION_RE.search(q)
                         or replies._VERBATIM.search(q)):
        return Plan("direct", model)

    # 清晰请求走快路径，语义模糊的请求最多额外调用一次本地模型。
    source = "direct"
    if not explicit and not live and core._FAST_ONLY.fullmatch(q):
        return Plan("direct", model)
    if not explicit and _BASIC.search(q) and not re.search("今天|今日|当前|现在|最近|最新|昨天|明天", q):
        source = "knowledge" if _KNOW.search(q) else "direct"
    elif explicit or live:
        source = "web"
        if core.allow_retry(data, model) and re.search("分析|推理|深入|对比|比较|为什么|原因", q):
            model = core.MODEL
    elif _KNOW.search(q) and re.search("区别|区分|概念|原理|定义|讲讲|基础", q):
        source = "knowledge"
    elif not core._FOLLOW_UP.fullmatch(q) and not core.DEEP_CODE_RE.search(q):
        decision = classify(q, history)
        if decision:
            source = decision["source"]
            # 模型误判为追问时，不能把无关的旧消息一并提交给搜索服务。
            if decision["follow"] and re.search(r"^(那|还有|这个|那个|他|她|它|这里|那里|刚才|上面|再)", q):
                follow = True
            if decision["deep"] and core.allow_retry(data, model):
                model = core.MODEL
        elif _KNOW.search(q) and model != core.MODEL:
            source = "knowledge"
        elif ambiguous and history and history[-1].get("model") == core.MODEL:
            model = core.MODEL

    if source == "memory":
        # 模型不可以借故查询无关的历史。
        if re.search(r"记得|记忆|聊过|说过|提过|问过|曾经|我的|上回|刚才", q):
            return Plan("memory", model, q)
        return Plan("direct", model)
    if source == "clock":
        if re.search(r"几点|日期|星期几|几号|时间|周几|几月", q) and not re.search(r"明天|昨天|时差|美国|纽约|东京|伦敦", q):
            return Plan("clock", model, q)
        return Plan("direct", model)
    if source == "web":
        # 自动搜索仅沿用公开的实时话题，明确要求“搜一下”时才复用其他问题。
        use_topic = follow and (explicit or _LIVE.search(topic) or _WEB.search(topic))
        query = _query(q, topic if use_topic else "")
        if not query:
            return Plan("clarify", model, "云云还缺一个搜索主题，你想查什么？")
        return Plan(source, model, query)
    if source == "knowledge":
        return Plan(source, model, (topic + " " + q).strip() if follow else q)
    return Plan(source, model)
