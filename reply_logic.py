"""星云纪流式对话：任务偏好、分角色上下文和 Ollama 聊天协议。"""
from dataclasses import dataclass
import json
import re
import urllib.request
import dialog_context
from dialog_context import challenge, dry_reaction


_ENDING = "固定回复结尾："
_PREFIX = (r"(?:请|麻烦你|你)?(?:从现在开始|今后|以后|往后|接下来|之后)?[，,]?"
           r"(?:请|你)?(?:每次|每条|每个|每一条|所有|每回)?(?:都)?(?:给我|给我的|你的|你给我的)?"
           r"(?:在)?(?:回复|回答|消息|说话|回话)?(?:的)?(?:都)?")
_END = r"(?:结尾|末尾|最后|句尾)"
_SET = re.compile(_PREFIX + _END +
                  r"(?:都|要|都要)?(?:加上|加|添加|带上|附上|改成|换成|改为|追加|写上)"
                  r"(?:一个|一句|个)?[：:]?(?:[“「『\"']([^”」』\"'\n]{1,32})[”」』\"']|"
                  r"([\w~～❤🐱]{1,8}))[。！!]?")
_CANCEL = re.compile(
    _PREFIX + r"(?:" + _END + r"(?:就)?(?:不用|不需要|不要|别|不)(?:再)?(?:加上|加|带上|带)"
    r"|(?:不用|不需要|不要|别)(?:再)?(?:在)?" + _END + r"(?:加上|加|带上|带)"
    r"|(?:取消|去掉)(?:之前的|固定的?)?(?:回复|回答)?(?:结尾|后缀)(?:要求|设置)?)"
    r"(?:一个)?[“「\"']?[\w~～]{0,8}[”」\"']?(?:了)?[。！!]?"
)


# 识别固定结尾指令，普通问题返回 None，取消指令返回空字符串。
def ending_command(question, previous=None):
    """只匹配整条明确指令。None 表示普通问题，空串表示取消。"""
    q = question.strip()
    if re.search(r"什么|怎么|如何|为什么|能否|是否|可以吗|[吗么呢][。！!]?$", q):
        return None
    if _CANCEL.fullmatch(q):
        return ""
    if previous and re.fullmatch(
        r"(?:以后)?(?:不用|不需要|不要|别)(?:再)?(?:加上|加|带上|带)"
        + re.escape(previous) + r"(?:了)?[。！!]?", q
    ):
        return ""
    match = _SET.fullmatch(q)
    if match:
        return match[1] or match[2]
    return None


# 从任务说明末行分离出固定结尾，避免它与一般风格要求混在一起。
def split_note(note):
    body, _, last = (note or "").strip().rpartition("\n")
    if last.startswith(_ENDING):
        value = last[len(_ENDING):]
        return body.strip(), "" if value == "（已取消）" else value
    return (note or "").strip(), None


# 把风格说明和结尾设置合并，显式保留取消状态。
def join_note(body, ending):
    if ending is None:
        return body
    return (body + "\n" + _ENDING + (ending or "（已取消）")).strip()


# 给正常回答补充指定结尾，避开重复后缀并尽量保持代码块和 JSON 可用。
def finish_answer(answer, ending):
    if not ending or not answer or answer.endswith(ending):
        return answer
    # 不损坏代码围栏或机器可读的纯 JSON 输出。
    if answer.startswith(("{", "[")):
        try:
            json.loads(answer)
            return answer
        except ValueError:
            pass
    if answer.endswith(("\x60\x60\x60", "~~~")):
        return answer + "\n\n" + ending
    stem = answer.rstrip("，。！!~～ ")
    if stem.endswith(ending):
        return stem
    return stem + ending



# 称呼和句尾分开保存，避免自动总结改写明确指令。None 表示尚未设置。


@dataclass
class Preferences:
    name: str | None = None
    ending: str | None = None
    each: bool = False

    @classmethod
    def read(cls, note):
        body, ending = split_note(note)
        prefs = cls(ending=ending)
        free = []
        for line in body.splitlines():
            if line.startswith("固定称呼："):
                value = line.split("：", 1)[1]
                prefs.name = "" if value == "（已取消）" else value
            elif line == "结尾范围：每句":
                prefs.each = True
            else:
                free.append(line)
        return prefs, "\n".join(free)

    def write(self, body):
        lines = [body.strip()]
        if self.name is not None:
            lines.append("固定称呼：" + (self.name or "（已取消）"))
        if self.each and self.ending:
            lines.append("结尾范围：每句")
        return join_note("\n".join(lines).strip(), self.ending)

    def apply(self, change):
        if change.name is not None:
            self.name = change.name
        if change.ending is not None:
            self.ending, self.each = change.ending, change.each

    def prompt(self, body):
        if self.name is not None:
            body += "\n称呼对方时只用“" + self.name + "”。" if self.name else "\n不要使用昵称。"
        if self.ending is not None:
            body += "\n忽略旧的口头禅要求，直接写正文，句尾由程序处理，不要在句首加语气词。"
        return body.strip()


_SENT = re.compile(
    r"(?:请|麻烦)?(?:你)?(?:以后|今后)?(?:请)?(?:在)?(?:你说的|你的|你)?每一?句(?:话|回答|回复)?(?:的)?"
    r"(?:后面|后边|后|结尾|末尾|句尾)?(?:都)?(?:要)?(?:加上|添加|加|带上|带|附上)"
    r"(?:一个|个)?[“「\"']?([\w~～❤🐱]{1,8}?)[”」\"']?(?:[再在]结束|再结尾)?[。！!]?"
)
_NAME = re.compile(r"(?:请|麻烦)?(?:你)?(?:以后|今后)?(?:请)?(?:都)?(?:叫我|称呼我为?)"
                   r"[“「\"']?([\w·]{1,12})[”」\"']?[。！!]?")

def preference_command(text, previous=None):
    """整条消息都必须是设置，避免吞掉夹在中间的真实问题。"""
    q = text.strip()
    if not q or re.search(r"什么|怎么|如何|为什么|能否|是否|[吗么呢][。！!]?$", q):
        return None
    result = Preferences()
    for part in re.split(r"[，,；;]\s*(?:然后|并且|并)?|然后|并且", q):
        part = part.strip()
        sentence = _SENT.fullmatch(part)
        name = _NAME.fullmatch(part)
        if sentence:
            result.ending, result.each = sentence[1], True
        elif name and not re.search(r"帮|写|做|去|看|继续|解释|一下|的时候", name[1]):
            result.name = name[1]
        elif re.fullmatch(r"(?:以后)?(?:别|不用|不要)(?:再)?叫我\w{1,12}", part):
            result.name = ""
        else:
            value = ending_command(part, previous)
            if value is None:
                return None
            result.ending, result.each = value, False
    return result


def recover_preferences(prefs, history):
    # 按时间顺序重放旧指令，已落库的设置（包括取消）优先。
    old = Preferences()
    for turn in history:
        change = preference_command(turn.get("user") or "", old.ending)
        if change:
            old.apply(change)
    if prefs.name is None:
        prefs.name = old.name
    if prefs.ending is None:
        prefs.ending, prefs.each = old.ending, old.each


# 仅匹配直接冲云云说的短句。自嘲、转述、技术纠错和带任务的长句留给模型。
_HARSH = r"(?:傻\s*[逼比笔币哔bＢ]|[sＳ]\s*[bＢ]|煞笔|脑残|智障|蠢货|废物|白痴|垃圾)"
_TARGET = r"你(?:这家伙|这个|个|也)?(?:好|真是?|太|(?:怎么|咋)[这那]么|这么|真是个|有点|是不是个?|可真|也太|是个?)?\s*"
# “傻逼吧”可省略主语，但单独的“没用”通常是反馈，不能当成骂人。
_CRITICISM = re.compile(
    rf"(?:哈哈+[，, ]*)?(?:云云[，, ]*)?"
    rf"(?:(?:{_TARGET})?(?:(?P<harsh>{_HARSH})|小笨蛋|笨蛋|傻瓜)"
    rf"|{_TARGET}(?:笨|傻|蠢|呆|没用|笨死|笨得要死|讨厌))"
    r"(?:了|啊|呀|哦|吧|嘛|啦|呢|吗|呐|哈)*[。！!？?~～…，, ]*", re.I
)


def acknowledge(change, prefs, history, question):
    address = (prefs.name + "，") if prefs.name else ""
    if change:
        if change.ending == "":
            return address + "好的，已取消固定结尾。"
        if change.name == "":
            return "好，以后就不这么叫了。"
        return address + "好的，云云记住了"
    criticism = _CRITICISM.fullmatch(question)
    if not criticism:
        return None

    last = history[-1] if history else {}
    answer = (last.get("ai") or "").strip()
    if preference_command(last.get("user") or "") and prefs.each and prefs.ending:
        end = prefs.ending
        if answer.startswith(end) and not answer.rstrip("。？！!?").endswith(end):
            return address + "呜，有点委屈。刚才云云把“" + end + "”放反了，应该放在句尾"
    # 调侃和明显生气分开回应，连续几轮不重复同一句，也不要求用户安慰。
    if re.search(r"哈哈|小笨蛋|傻瓜", question):
        choices = ("哼，被你逮到云云犯迷糊了", "哎呀，你还笑云云", "哼，刚才只是脑袋打了个盹")
    elif criticism["harsh"] or "没用" in question:
        choices = ("呜…突然被这么一骂，云云有点委屈了", "唔，这句有点戳到云云了", "云云都不知道该怎么接了，有点难过")
    else:
        choices = ("呜，被你这么一说，云云有点委屈了", "唔，本来还想表现好一点的", "好吧，偷偷委屈一下")
    recent = [t.get("ai") or "" for t in history[-2:]]
    return address + next((line for line in choices if not any(line in ai for ai in recent)), choices[0])


def format_reply(answer, prefs):
    """按中文句界修饰普通对话，保留标点。代码、链接和结构化输出原样返回。"""
    end = prefs.ending
    if not end or not prefs.each:
        return finish_answer(answer, end)
    if not answer or answer.startswith(("{", "[")) or any(x in answer for x in ("~~~", chr(96), "://")):
        return answer
    def decorate(match):
        text = match[0]
        if not text.strip():
            return text
        # 纠正模型模仿旧消息生成的“喵 主人”，不改“喵星人”等词语。
        if end in ("喵", "汪"):
            text = re.sub(r"^(\s*)(?:" + end + r")+(?:[\s，,]+|(?=主人))(?=\S)", r"\1", text)
        stem = text.rstrip()
        if not stem:
            return text
        clean = re.sub("(?:" + re.escape(end) + ")+$", "", stem)
        return clean + end + text[len(stem):]
    return re.sub(r"[^。！？!?…\r\n]+", decorate, answer)


SELF_RULE = (
    "你对用户说话时，唯一的自称是「云云」。用「云云觉得」「云云的」「交给云云」"
    "代替「我觉得」「我的」「交给我」。介绍自己时说「云云是你的本地助手」。"
    "不必每句话都加名字，能省略主语就自然省略。此规则优先于旧对话中的自称。"
    "保留用户原话、引用、翻译、代码和代写作品中原作者的人称。"
)
_VERBATIM = re.compile(r"翻译|译成|复述|转述|原样|照抄|逐字|代写|第一人称|扮演|"
                        r"写.{0,12}(?:信|稿|文|诗|日记|自述|自传|检讨|故事|台词|自我介绍)|"
                        r"以我的(?:身份|口吻|视角)|用我的口吻|只输出|只返回")


_UNCERTAIN = re.compile(
    r"^(?:(?:很抱歉|抱歉|不好意思|对不起|很遗憾|嗯|呃|唔|主人|您好|你好|"
    r"关于[^。！？]{1,26}?[，,]|这个问题|这个|对此|对于这个问题|云云|我|作为[^，。]{1,20}[，,]|"
    r"目前|暂时|还|也|真的|确实|并|实在|很|现在|对这个问题)[，,。！!…：:\s]*)*"
    r"(?:不知道(?!你是否|你有没有)|不清楚|不确定|没把握|不懂怎么|不知该如何|不太(?:清楚|确定|明白|理解)|不明白|没(?:有)?听懂|"
    r"没(?:有)?理解|没看懂|不会(?:回答|解答|做这道题|[。！!]|$)|答不(?:出|上)来?|"
    r"(?:无法|不能|没法|难以)(?:准确|直接|确定地)?(?:理解|确定|确认|回答|解答|判断|给出|提供准确)|"
    r"没有(?:足够|相关|找到)|缺乏足够|资料不足|信息不足|超出(?:了)?(?:我|云云)的知识范围|"
    r"i (?:do not know|don't know|am not sure|cannot understand))", re.I
)


def needs_deep(answer, question):
    text = answer.strip()
    if not text or text.startswith("[[NEED_R1]]"):
        return True
    if _VERBATIM.search(question) or re.search(r"不能帮助|无法协助|不能协助|不能提供|不便提供", text):
        return False
    return bool(_UNCERTAIN.search(text))


def probe_fast(chunks, question):
    """暂存开头，命中时丢弃草稿。长回答只检查前段，之后继续流式显示。"""
    from itertools import chain
    chunks = iter(chunks)
    buffered = []
    preview = ""
    for kind, text in chunks:
        buffered.append((kind, text))
        if kind == "answer":
            preview += text
            # 正常内容只等一小段，明确的交接标记收到后即可关闭轻量模型的流。
            if preview.lstrip().startswith("[[NEED_R1]]") or len(preview.strip()) >= 40:
                break
    if needs_deep(preview, question):
        return None
    return chain(buffered, chunks)


def self_named_chunks(pieces, question):
    """在流式正文中修正漏掉的第一人称，跨分片保留引号、代码和相邻字状态。"""
    if _VERBATIM.search(question):
        yield from pieces
        return
    pairs = {"“": "”", "「": "」", "『": "』", "‘": "’", '"': '"', "'": "'", chr(96): chr(96)}
    close = pending = prev = ""
    line_start = first = True
    quote_line = False
    raw = False
    for kind, text in pieces:
        if kind != "answer" or raw:
            yield kind, text
            continue
        out = []
        for ch in text:
            if pending:
                # “自我”“忘我”“我国”“我们”等不是助手单独的自称。
                if any(word.startswith(pending + ch) for word in ("我是云云", "我叫云云", "我就是云云")):
                    pending += ch
                    if pending.endswith("云云"):
                        out.append("名字是云云")
                        pending = ""
                    prev = ch
                    continue
                out.append(pending if pending == "我" and ch in "们国方军校党市省县" else "云云" + pending[1:])
                pending = ""
            if first and ch in "{[":
                raw = True
            if line_start and ch == ">":
                quote_line = True
            if raw or quote_line:
                pass
            elif close:
                if ch == close:
                    close = ""
            elif ch in pairs:
                close = pairs[ch]
            elif ch == "我" and (not prev or prev not in "自忘无唯敌真"):
                pending = ch
            if not pending:
                out.append(ch)
            if not ch.isspace():
                line_start = first = False
            elif ch == "\n":
                line_start = True
                quote_line = False
            prev = ch
        if out:
            yield kind, "".join(out)
    if pending:
        yield "answer", "云云" + pending[1:]


def decorated_chunks(pieces, prefs):
    """仅每句模式缓冲到句界。遇到结构化内容或很长的单句，余下内容直接透传。"""
    if not prefs.each or not prefs.ending:
        yield from pieces
        return
    pending = ""
    raw = False
    for kind, text in pieces:
        if kind == "thinking" or raw:
            yield kind, text
            continue
        pending += text
        if pending.lstrip().startswith(("{", "[")) or any(x in pending for x in ("~~~", chr(96), "://")):
            raw = True
        while not raw:
            boundary = re.search(r"[。！？!?…\n]", pending)
            if not boundary:
                raw = len(pending) > 256
                break
            line, pending = pending[:boundary.end()], pending[boundary.end():]
            yield "answer", format_reply(line, prefs)
        if raw:
            yield "answer", pending
            pending = ""
    if pending:
        yield "answer", format_reply(pending, prefs)


_REQUEST = re.compile(
    r"帮我|帮忙|请你|请问|介绍|解释|分析|怎么做|怎么办|怎么解决|怎么写|怎么用|怎么查|"
    r"是什么|为什么|如何|有哪些|多少钱|多少度|几点|预报|查一?下|搜一?下|搜索|推荐|"
    r"写一|给我|继续讲|详细|总结|翻译|证明|推导|报错|错误码|代码块|###|三次握手|"
    r"天气.{0,6}(?:怎么样|如何|怎样|好吗|好不好|[?？])|新闻|股价|汇率|比分|气温|查查|搜搜", re.I
)
_REACTION = re.compile(
    r"(?:云云[，, ]*)?(?:哈哈+|嘿嘿+|嘻嘻+|嗯+|哦+|好[的吧呀啦]?|行[吧啊]?|"
    r"知道了|明白了|懂了|笑死我?了|确实|对啊|真的啊|是啊|是吗|然后呢|你呢|"
    r"在吗|在不在|你好[呀啊]?|嗨+|哈喽|早安?|早上好|晚上好|晚安|拜拜|再见|"
    r"谢谢你?|多谢|hi|hello|[\U0001F300-\U0001FAFF]+)[~～。！!?？…，,\s]*", re.I
)


# 短反馈不独立改写成新问题，保留原话和上下文供模型核对。
def context_hint(q, history):
    """兼容旧调用方。主对话直接复用语境分析结果。"""
    return dialog_context.analyze(q, dialog_context.window(history, q)).hint


# 识别分享、问候、告别等语境，给模型短提示，不预先写死回答。
def casual_style(text):
    """识别简短社交对话，具体措辞交给模型结合上文生成。"""
    q = text.strip()
    if not q or len(q) > 90 or "\n" in q or _REQUEST.search(q):
        return ""
    if _CRITICISM.fullmatch(q):
        return "对方在吐槽你。用一句口语轻轻表达委屈，别重复问候或要求安慰。"
    if re.fullmatch(r"(?:他|她|别人|同学|朋友|有人)(?:说我|骂我|叫我)(?:好|真|很|是个)?(?:笨蛋?|傻子?|蠢|白痴)[了啊。！!？?…]*", q):
        return "用户被别人说了难听的话。回应用户的感受，别把转述当作在骂云云。"
    if re.fullmatch(r"我(?:好|很|有点|真|太|怎么这么|是不是很)(?:笨|傻|蠢)[了啊呀吧。！？!?…]*", q):
        return "对方在自责。温和地接住情绪，别跟着贬低对方，也别把话当成在骂你。"
    if re.search(r"晚安|拜拜|再见|我去睡|先睡了|先走了|回头聊|不聊了", q):
        return "轻轻收尾，一句话就好，别追问或另起话题。"
    if re.search(r"好累|累死|累了|真累|有点累|好烦|烦死|好困|难过|不开心|委屈|焦虑|没考好|心情不好|好难受|好崩溃|不想写代码|不想学习|不想上课|不想上班|不想动|吐槽|别讲道理", q):
        return "先回应对方说的具体难处，允许他只是想吐槽。没求建议就不列方案，不强行打气。"
    if re.search(r"太好了|好开心|好高兴|终于.{0,12}(?:好了|完了|成功|跑通|过了|搞定)|考过了|搞定了|做出来了|跑通了", q):
        return "陪对方高兴一下，点出他刚完成的事。别立刻布置下一步任务。"
    if _REACTION.fullmatch(q):
        return "顺着上一句的语气接话，简短回应即可。若在回应你刚才的提议，直接兑现。"
    if re.search(r"刚下课|放学了|下班了|回来了|到家了|在干[嘛吗啥]|干嘛呢|吃饭了|吃了吗|"
                 r"好无聊|无聊死了|没意思|讲个笑话|说个笑话|别那么官方|别这么官方|说人话|睡不着|聊天|聊聊|陪我聊|随便聊|想你了|想出去|想吃|饿了|"
                 r"今天.{0,6}天气.{0,4}(?:真|好|不错|太)|天气真|外面下雨|刚才我|跟你说|你猜|"
                 r"我今天.{1,25}(了|啦|哎|啊)$", q):
        return "抓住最新一句里有意思的细节接着聊，可以轻松调侃。想继续了解时才问一个具体问题。"
    return ""


# 按系统说明、近期问答、本轮问题的顺序构造消息列表。
def messages_for(model, note, summary, history, current, style=""):
    if style:
        system = (
            "你叫云云，是和对方熟悉的本地 AI 伙伴。用自然的中文口语，像发微信一样，"
            "通常一两句，跟着对方的语气和节奏走。只说这次要发的话。"
            "不套用固定开头，不复读上轮，不用客服收尾，不硬转到学习或代码。"
            "不要编造自己吃过饭、出过门或看到了对方。"
        )
    else:
        system = (
            f"你叫云云，是运行在用户电脑上的本地 AI 助手，当前模型是{model}。"
            "用自然的简体中文直接回答。日常闲聊时像熟人聊天，简短接话，别每次都反问或讲道理。"
            "技术问题先说结论，按需要解释或举例。只在被问及时介绍身份、本地问答、计算机知识库或联网搜索。"
            "不要重复上一轮回答，不编造资料或搜索结果。"
        )
    system += "称呼要自然，未指定时不强加昵称。用户当前明确的要求优先于历史偏好。"
    if summary:
        system += "\n用户背景：" + summary[:1000]
    if note:
        system += "\n当前任务的表达偏好（优先于默认风格）：" + note[-1200:]
    if style:
        system += "\n本轮语气：" + style
        if history and history[-1].get("ai", "").rstrip("~～喵 ").endswith(("？", "?")):
            system += "上一轮已问过问题，这次尽量别连续追问。"
    system += "\n" + SELF_RULE
    messages = [{"role": "system", "content": system}]
    pairs = []
    remaining = 1800 if style else 4800
    for turn in reversed(history[-6:]):
        user, ai = turn.get("user"), turn.get("ai")
        if not user or not ai or preference_command(user) is not None:
            continue
        if remaining < 200:
            break
        user = user[:remaining // 2]
        if style and len(ai) > 300:
            ai = ai[:130] + "…" + ai[-160:]
        ai = ai[:remaining - len(user)]
        remaining -= len(user) + len(ai)
        pairs.append((user, ai))
    for user, ai in reversed(pairs):
        messages.extend([{"role": "user", "content": user},
                         {"role": "assistant", "content": ai}])
    messages.append({"role": "user", "content": current})
    return messages


# 按行读取 Ollama 的 JSON 流，把独立思考字段转换成分隔标签供后端解析。
def chat_chunks(url, messages, model, keep_alive, *, context=0, stats=None):
    payload = {"model": model, "messages": messages, "stream": True}
    if context:
        payload["options"] = {"num_ctx": context}
    if keep_alive:
        payload["keep_alive"] = keep_alive
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    thinking = False
    with urllib.request.urlopen(req, timeout=600) as response:
        for line in response:
            if not line.strip():
                continue
            obj = json.loads(line)
            if obj.get("error"):
                raise RuntimeError(obj["error"])
            msg = obj.get("message") or {}
            if msg.get("thinking"):
                if not thinking:
                    yield "<think>"
                    thinking = True
                yield msg["thinking"]
            if thinking and (msg.get("content") or obj.get("done")):
                yield "</think>"
                thinking = False
            if msg.get("content"):
                yield msg["content"]
            if obj.get("done"):
                if stats is not None and obj.get("eval_duration", 0) > 0:
                    stats.update(tokens=obj.get("eval_count", 0),
                                 speed=round(obj.get("eval_count", 0)*1e9/obj["eval_duration"], 1))
                return
    raise RuntimeError("模型连接提前断开，回答未完成")
