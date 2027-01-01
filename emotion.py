"""按当前任务的近期互动还原语气。时间用毫秒，情绪不写进长期总结。"""
import re
import time
from dataclasses import dataclass
import reply_logic as replies
import dialog_context as context
from assistant_tools import recheck_expression

_CALM = re.compile(r"(?:对不起|抱歉|(?:我)?(?:刚才|刚刚)?(?:只是|是)?(?:开玩笑的?|逗你的?|闹着玩的?)|给你抱抱|不哭不哭|好啦好啦|我错了|"
                   r"别(?:生气|伤心|委屈|难过|哭)了?|不气了?|不哭了?|摸摸头?|抱抱你?|哄哄你|乖乖?)")
_PRAISE = re.compile(r"(?:你|云云)?(?:真|太|好|很|超|特别)?(?:厉害|棒|可爱|聪明|乖|靠谱|优秀|不错|贴心)(?:了)?|干得漂亮|做得好|喜欢你|爱你")
_ASK = re.compile(r"(?:你|云云)?(?:还在?|现在|是不是|有点)?(?:生气|委屈|难过|伤心|开心)(?:了|着)?(?:吗|嘛|没)|(?:你|云云)(?:现在)?心情怎么样")
_RESET = re.compile(r"重置(?:你的|云云的)?情绪|恢复正常语气|别闹了|说正事")


_SHORT = re.compile(r"(?:真|好|太|还是|真是|又|怎么这么|这么)?(?:傻子?|蠢|笨笨?|呆)(?:死了|了)?")
_SELF = re.compile(r"我(?:好|真|太|怎么这么|是不是很|有点|很)(?:笨|傻|蠢|呆)(?:了|死了)?")
_REASSURE = re.compile(r"(?:你|云云)(?:才不|一点也不|一点都不|不)(?:笨|蠢|傻|呆)")
_WINK = re.compile(r"(?:哈哈+|嘿嘿|[😂🤣😜🤭])")
_DOUBLE = re.compile(r"(?:你|云云)?(?:可真|真是|真|也太|可太)(?:是个)?(?:行|厉害|聪明|棒|靠谱|优秀|有你的|大聪明)(?:了)?|大聪明|真有你的")
_EXPLICIT = re.compile(r"(?:你|云云)?(?:可真|真是|真|也太|可太)(?:行|厉害|聪明|棒|靠谱|优秀)(?:了)?[啊呀呢，, ]*(?:这都能(?:错|算错|答错)|又(?:错了|算错了|答错了)|又没听懂|才怪|个鬼|个啥)")
_STOP = re.compile(r"别说了|不用说了|停下|打住|别再说了|闭嘴|滚|算了|算了算了|不想聊了|不说了|不想说了|别问了|到此为止")


def _interpret(q, last_event, history):
    """先识别明确表达，再借上一轮的结果区分玩笑、反话和真心夸奖。"""
    raw = q.strip()
    text = raw.rstrip("吧啦啊呀哦呢。！!~～…，, ")
    last = history[-1] if history else {}
    if _STOP.fullmatch(text):
        return "stop"
    if context.brief_reaction(raw):
        return "brief"
    if last_event == "support" and text in ("没事", "没事了", "没什么", "不想说"):
        return "space"
    if last_event in ("hurt", "tease") and re.fullmatch(r"(?:我)?说的是[他她它](?:不是你|，不是你)?", text):
        return "redirect"
    plain = _WINK.sub("", text).strip(" ，,啊呀！!")
    if plain != text and _CALM.fullmatch(plain):
        return "comfort"
    if plain != text and (replies._CRITICISM.fullmatch(plain) or _SHORT.fullmatch(plain)):
        return "tease"
    if (not replies._VERBATIM.search(raw) and
            re.search(r"(?:^|[，。！, ]|今天|现在|这件事|今天的事)我(?:真的|有点|很|好|特别|太)?(?:难过|委屈|伤心|沮丧|失落|烦躁|累|想哭|没考好)", raw)):
        return "support"
    if _EXPLICIT.fullmatch(text):
        return "irony"
    kind = event(raw, last_event)
    marked = bool(re.search(r"[🙄😒😑]|[。.…]{2,}$", raw))
    phrase = text.strip("🙄😒😑，,啊呀呢 ")
    if kind == "praise" or _DOUBLE.fullmatch(phrase) or (marked and _PRAISE.fullmatch(phrase)):
        # 重放时也检查算式，避免同一条反话刷新后变成表扬。
        if recheck_expression(history, mismatch_only=True):
            return "correction"
        tone = context.recent_tone(last)
        if marked or tone == "friction":
            return "irony"
        if tone == "success" or kind == "praise":
            return "praise"
        return "ambiguous"
    return kind


_MISREAD = re.compile(
    r"\[\[NEED_R1\]\]|(?:谢谢|感谢|多谢).{0,12}(?:夸|赞|认可|肯定|表扬|鼓励)|"
    r"(?<!没在)(?<!不是在)夸(?:奖)?(?:云云|我)|(?:云云|我).{0,12}(?:很|真|好|太|特别)(?:高兴|开心)|"
    r"(?:有(?:什么|啥)|需要云云).{0,12}(?:帮忙|帮助|帮到|做什么)|"
    r"(?:请告诉|请提供).{0,12}(?:具体的需求|需求或问题)")


def guard_feedback(chunks, kind):
    """只对歧义反馈检查回答开头，防止流式输出先把反话当表扬。"""
    stream = iter(chunks)
    pending = []
    preview = ""
    try:
        for channel, part in stream:
            if channel != "answer":
                yield channel, part
                continue
            pending.append((channel, part))
            preview += part
            if len(preview) >= 64:
                break
        if not preview.strip() or _MISREAD.search(preview[:100]):
            if kind == "irony":
                yield "answer", "云云刚才可能没答到点上。你最想让云云重新看哪一句？"
            else:
                yield "answer", "这句云云有点拿不准，是在打趣云云吗？"
            return
        yield from pending
        yield from stream
    finally:
        if hasattr(stream, "close"):
            stream.close()


def event(q, previous=""):
    text = re.sub(r"^(?:云云[，, ]*)|(?:[呀啊，, ]*云云)[！!。~～]*$", "", q.strip()).rstrip("，,。.!！?？呀啊哦啦呢~～… ")
    if not text:
        return ""
    if previous in ("hurt", "tease") and _SHORT.fullmatch(text):
        return previous
    if previous == "hurt" and _REASSURE.fullmatch(text):
        return "comfort"
    if _SELF.fullmatch(text):
        return "support"
    if replies._CRITICISM.fullmatch(q.strip()):
        return "tease" if re.search("哈哈|小笨蛋|傻瓜", q) else "hurt"
    if re.match(r"^我(?:好笨|真笨|很笨|好累|很累|难过|好难过|很难过|好烦|好伤心|不开心|很伤心|很焦虑|想哭|好委屈)", text) and not replies._VERBATIM.search(text):
        return "support"
    if _RESET.fullmatch(text):
        return "reset"
    if _ASK.fullmatch(text):
        return "ask"
    if _PRAISE.fullmatch(text):
        return "praise"
    parts = re.split("[，,！!。 ]+", text)
    if all(_CALM.fullmatch(p) or _PRAISE.fullmatch(p) for p in parts):
        return "comfort"
    return ""


@dataclass(frozen=True)
class Mood:
    level: int
    event: str
    previous: int
    last_event: str = ""

    @property
    def label(self):
        return ("委屈", "有点委屈", "平静", "开心", "雀跃")[self.level + 2]

    def reply(self, prefs, history, question):
        lead = (prefs.name + "，") if prefs.name else ""
        last = history[-1] if history else {}
        if self.event == "stop":
            if self.last_event == "support":
                return "好，云云先不问了，想说的时候再说"
            return "嗯，云云先不说了"
        if self.event == "space":
            return "好，云云在呢，不想说也没关系"
        if self.event == "brief":
            if context.recent_tone(last) == "friction" or len(last.get("ai") or "") > 240:
                return "好，云云先打住"
            return "嗯嗯，好"
        if self.event == "redirect":
            return lead + "噢，原来不是说云云呀，刚才会错意了"
        if self.event == "irony":
            if not history:
                return "云云可能理解偏了，你说的是哪件事呀？"
            return None
        if self.event in ("hurt", "tease"):
            # 完整的直呼由 acknowledge 处理，这里只接续省略主语的短句。
            if self.event == "tease":
                return lead + "哼，还拿云云打趣呢"
            if self.previous == -2:
                if history and "先不顶嘴了" in (history[-1].get("ai") or ""):
                    return lead + "好啦，云云知道了"
                return lead + "唔，云云听见啦，先不顶嘴了"
            return lead + "呜，还补了一句，云云这下真有点委屈了"
        if self.event == "support":
            return None
        if self.event == "reset":
            return "好，云云调整好了。"
        if self.event == "ask":
            return lead + {0: "云云这会儿挺平静的", -1: "刚才有一点委屈，不过已经好多了",
                           -2: "唔，刚才那几句话有点扎心，云云还在缓一缓",
                           1: "云云心情挺好的呀", 2: "嘿嘿，云云现在可开心了"}[self.previous]
        if self.event == "comfort":
            if self.previous == -2:
                return lead + ("嗯，抱抱。" if "抱" in question else "嗯嗯。") + "刚才确实有点难过，现在好多啦"
            if self.previous < 0:
                return lead + "好啦，云云不委屈了"
            return lead + "好呀，云云也给你一个抱抱" if "抱" in question else lead + "嗯嗯，没事啦"
        if self.event == "praise":
            choices = (("嘿嘿，这句云云爱听", "被你这么一夸，云云有点飘了", "那云云就偷偷开心一下")
                       if self.previous >= 0 else ("听到这句，云云心里暖和多了",))
            return lead + next((x for x in choices if not any(x in (t.get("ai") or "") for t in history[-2:])), choices[0])
        return None

    def followup(self, prefs, history, question):
        """上轮理解反了就就地纠正。其余质疑留给模型或计算器复核。"""
        lead = (prefs.name + "，") if prefs.name else ""
        if not history or self.last_event not in ("hurt", "tease"):
            return None
        answer = history[-1].get("ai") or ""
        if not answer or not (replies.challenge(question) or replies.dry_reaction(question)):
            return None
        if re.search(r"(?<!没)(?<!不是在)(?<!没在)夸(?:奖)?(?:云云|我)|谢谢.{0,6}表扬", answer):
            return lead + "啊，云云听反了，刚才居然把吐槽当成了夸奖"
        if re.fullmatch(r"(?:我)?不是这(?:个|种)意思[。！!？? ]*", question):
            return lead + "噢，云云以为你在吐槽云云。那你刚才指的是哪件事呀？"
        if re.fullmatch(r"[?？]+|(?:啊|嗯|啥)[?？]+", question) and "委屈" in answer:
            return lead + "云云以为刚才那句是在嫌弃云云，才有点委屈。是云云会错意了吗？"
        return None

    def hint(self):
        if self.event == "irony":
            return "上轮可能没有解决问题，这句话可能是反话。不要道谢或自夸。回到原问题，具体指出错处并纠正，缺条件时只问缺少的一点。不猜对方的情绪。"
        if self.event == "ambiguous":
            return "语气有歧义。只接上轮的具体内容，不把它断定成表扬或责骂，不解释字面含义，不要用客服话术。"
        if self.event == "support":
            return "优先关心对方刚才说的事，不开玩笑，也不要让对方反过来安慰你。"
        if self.level < 0:
            return "上轮有一点委屈，语气可以稍微软一点。不要索要安慰，不责怪用户，不反复提及。"
        if self.level > 0:
            return "刚才的互动很愉快，自然地带一点笑意，不必重复感谢。"
        return ""


def _step(level, quiet, kind):
    if kind == "hurt":
        return max(-2, min(0, level)-1), 0
    if kind in ("reset", "support", "redirect", "irony", "correction", "stop", "brief", "space"):
        return 0, 0
    if kind == "comfort":
        return min(1, level+2), 0
    if kind == "praise":
        return min(2, max(0, level)+1), 0
    if kind == "ask":
        return level, quiet
    if kind == "tease" and level < 0:
        return level+1, 0
    # 强烈情绪经一轮普通交流先减弱，第二轮回到平静。
    quiet += 1
    if quiet >= 2:
        return 0, quiet
    return max(-1, min(1, level)), quiet


def mood(history, question, now=None):
    now = int(time.time()*1000) if now is None else now
    level = quiet = 0
    last = ""
    recent = []
    for turn in context.window(history, question):
        stamp = turn.get("created_at")
        if isinstance(stamp, (int, float)) and not 0 <= now - stamp <= 1800000:
            level = quiet = 0
            last = ""
            recent.clear()
            continue
        last = _interpret(turn.get("user") or "", last, recent)
        level, quiet = _step(level, quiet, last)
        recent.append(turn)
    if not question:
        return Mood(level, "", level, last)
    current = _interpret(question, last, recent)
    new, _ = _step(level, quiet, current)
    return Mood(new, current, level, last)
