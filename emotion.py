"""按当前任务的近期互动还原语气。时间用毫秒，情绪不写进长期总结。"""
import re
import time
from dataclasses import dataclass
import reply_logic as replies

_CALM = re.compile(r"(?:对不起|抱歉|刚才开玩笑的?|开玩笑的?|给你抱抱|不哭不哭|好啦好啦|我错了|逗你的?|刚才是开玩笑的|刚刚开玩笑的|"
                   r"别(?:生气|伤心|委屈|难过|哭)了?|不气了?|不哭了?|摸摸头?|抱抱你?|哄哄你|乖乖?)")
_PRAISE = re.compile(r"(?:你|云云)?(?:真|太|好|很|超|特别)?(?:厉害|棒|可爱|聪明|乖|靠谱|优秀|不错|贴心)(?:了)?|干得漂亮|做得好|喜欢你|爱你")
_ASK = re.compile(r"(?:你|云云)?(?:还在?|现在|是不是|有点)?(?:生气|委屈|难过|伤心|开心)(?:了|着)?(?:吗|嘛|没)|(?:你|云云)(?:现在)?心情怎么样")
_RESET = re.compile(r"重置(?:你的|云云的)?情绪|恢复正常语气|别闹了|说正事")


def event(q):
    text = re.sub(r"^(?:云云[，, ]*)|(?:[呀啊，, ]*云云)[！!。~～]*$", "", q.strip()).rstrip("，,。.!！?？呀啊哦啦呢~～… ")
    if not text:
        return ""
    if replies._CRITICISM.fullmatch(q.strip()):
        return "tease" if re.search("哈哈|小笨蛋|傻瓜", q) else "hurt"
    if re.search(r"我(?:好笨|真笨|很笨|好累|很累|难过|好难过|很难过|好烦|好伤心|不开心|很伤心|很焦虑|想哭|好委屈)", text):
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

    @property
    def label(self):
        return ("委屈", "有点委屈", "平静", "开心", "雀跃")[self.level + 2]

    def reply(self, prefs, history, question):
        lead = (prefs.name + "，") if prefs.name else ""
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

    def hint(self):
        if self.event == "support":
            return "优先关心对方刚才说的事，不开玩笑，也不要让对方反过来安慰你。"
        if self.level < 0:
            return "上轮有一点委屈，语气可以稍微软一点。不要索要安慰，不责怪用户，不反复提及。"
        if self.level > 0:
            return "刚才的互动很愉快，自然地带一点笑意，不必重复感谢。"
        return ""


def mood(history, question, now=None):
    now = int(time.time()*1000) if now is None else now
    level = quiet = 0
    # 最多回看六轮；超过半小时自然恢复。旧版没有时间的记录仍按轮数衰减。
    for turn in history[-6:]:
        stamp = turn.get("created_at")
        if isinstance(stamp, (int, float)) and not 0 <= now - stamp <= 1800000:
            continue
        kind = event(turn.get("user") or "")
        if kind in ("hurt", "comfort", "praise", "reset", "support"):
            quiet = 0
            if kind == "hurt":
                level = max(-2, min(0, level)-1)
            elif kind in ("reset", "support"):
                level = 0
            elif kind == "comfort":
                level = min(1, level+2)
            else:
                level = min(2, max(0, level)+1)
        elif kind != "ask":
            quiet += 1
            if quiet >= 2:
                level = 0
    current = event(question)
    new = {"hurt": max(-2, min(0, level)-1), "comfort": min(1, level+2),
           "praise": min(2, max(0, level)+1), "reset": 0, "support": 0}.get(current, level)
    return Mood(new, current, level)
