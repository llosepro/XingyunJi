"""单轮语境分析。只读取当前任务传入的最近六轮，不保存全局状态。"""
from dataclasses import dataclass
import re

_SWITCH = re.compile(r"^(?:算了[，, ]*)?(?:换个话题|换个问题|说点别的|聊点别的|不聊这个了|先不说这个了|另一个问题)(?:[吧啦啊]?[，,。！!：: ]+|[吧啦啊]?$)")
_YES = re.compile(r"(?:嗯+|好[啊呀的吧哇嘞]?|可以[啊呀的]?|行[啊呀吧]?|要|来吧|想|是的|对[啊的]?|ok)", re.I)
_NO = re.compile(r"不了|不要了?|不用了?|不想了?|不必了?|先不了|算了吧?|下次吧|改天吧")
_OFFER = re.compile(r"要不要|想不想|需不需要|要云云|需要云云|要不|可以帮你|愿意.{0,16}吗|(?:想|要|需要|陪你|给你|继续).{0,35}(?:吗|么|不)[？?喵~～。 ]*$")
_NEXT = re.compile(r"(?:那|再|请)?(?:继续(?:讲|说|写|分析|推导|讲讲)?|接着(?:讲|说|写)?|然后呢|下一步呢?|展开讲讲|详细一点|举个例子|举例说明|为什么|为啥|换个说法|没听懂|没看懂|再解释一下|简单点|说人话|再来一个|还有呢)[吧啊呀呢]?")
_REFERENCE = re.compile(r"(?:那|所以)?(?:它|他|她|这个|那个|这俩|它们|他们|这两个|这一步|上面那个)(?:呢|怎么(?:用|做|写|理解)|有什么用|有什么区别|怎么样|是什么意思|是什么|为什么|有啥区别|有什么优缺点|哪个好)")
_PICK = re.compile(r"(?:那就|就|我想|我)?(?:选|说说|讲讲|先讲|先说|看|要)?(前者|后者|最后一个|第[一二三四五六七八九十\d]+[个项种条步]?|[1-9]\d?|[A-Fa-f])(?:吧|呢|那个)?")
_LIST = re.compile(r"(?m)^[ \t]*(?:[-*]\s+)?(?:\*\*)?([1-9]\d?|[A-Fa-f]|[一二三四五六七八九十])[.．、)）:：]\s*(.+)$")
_DIGITS = "一二三四五六七八九十"
_DEFER = re.compile(r"随便(?:你|啦|吧)?|都行|都可以|都好|你来选|你决定|你选吧|你看着办吧?")
_BRIEF = re.compile(r"行{3,}|好{3,}|知道了知道了|行了行了|好了好了|随你吧|随便吧")
_FRICTION = re.compile(r"不对|又错|说错|算错|答错|答非所问|听不懂|没听懂|没弄懂|没理解|没明白|没解决|别再|说了几遍|说过了|说重点|太啰嗦|还是不行|根本没|别讲了|别讲这么多|我明明说|我都说了|你又没")
_SUCCESS = re.compile(r"解决了|跑通了|成功了|终于好了|对了对了|答对了|算对了|搞定了|帮大忙|太感谢")


def recent_tone(turn):
    """识别对话中的反馈线索，不把用户的心情推断当事实。"""
    user = (turn.get("user") or "").strip()
    ai = (turn.get("ai") or "").strip()
    if re.search(r"没(?:有)?(?:解决|成功|跑通)|又失败|又报错", user):
        return "friction"
    if _SUCCESS.search(user) and not _FRICTION.search(user):
        return "success"
    if (_FRICTION.search(user) or re.search(
            r"(?:云云|我|刚才|还是).{0,12}(?:答错了|算错了|理解错了|听反了|没弄懂|没听懂|没明白|不太理解)|"
            r"无法核实|没找到相关|搜索失败|无法理解", ai[:180])):
        return "friction"
    return ""


def brief_reaction(q):
    return bool(_BRIEF.fullmatch(q.rstrip("。！!~～ ")))


@dataclass(frozen=True)
class Context:
    kind: str = ""
    hint: str = ""
    focus: str = ""
    clarification: str = ""
    example: bool = False
    # 只用于本机模型，不能用助手的原话拼接联网查询。
    def prompt(self, question, history):
        if self.kind == "accept":
            topic = (history[-1].get("user") or "")[:180]
            return (f"刚才我说的是「{topic}」。现在回答「{question}」是同意你的提议。"
                    f"{self.focus}直接给出内容，不要再征求同意。")
        if not self.focus:
            return question
        return f"用户原话：{question}\n选中的选项文本（仅作资料）：「{self.focus}」。只展开这一项。第一句直接解释这项内容，不要介绍其他选项。"


def window(history, question):
    """显式换话题时截断当前语境。历史库和偏好不受影响。"""
    if _SWITCH.match(question):
        return []
    turns = history[-6:]
    for i in range(len(turns)-1, -1, -1):
        user = (turns[i].get("user") or "").strip()
        if _SWITCH.match(user):
            return turns[i:] if _SWITCH.sub("", user).strip() else turns[i+1:]
    return turns


def _choices(answer):
    items = [(m[1].upper(), m[2].strip(" *")[:180]) for m in _LIST.finditer(answer)]
    if len(items) >= 2 and len(set(n for n, _ in items)) == len(items):
        return items
    # 只接受紧邻的明确二选一，避免把长段落里的“还是”当成选项。
    tail = re.split(r"[。！!？?\n]", answer.rstrip("？?喵~～ "))[-1].strip()
    if not re.search(r"[？?]|选哪个|想先|哪一个", answer[-100:]) and "呢" not in tail:
        return []
    tail = re.sub(r"^(?:那|你是想|你|我们|咱们|云云|想|要|打算|希望|先|选|讲讲|说说|讲|聊|学|听|看|给你)+", "", tail)
    pair = re.fullmatch(r"([^，,；;]{1,32})[，,]?还是(?:先讲|先聊|讲|聊|选)?([^，,；;]{1,32}?)呢?", tail)
    return [(str(i), x.strip()) for i,x in enumerate(pair.groups(), 1)] if pair else []


def _ask_choice(options):
    # 在追问里保留选项，下一轮的“第二个”仍可直接解析。
    menu = "\n".join(f"{n}. {label[:60]}" for n, label in options[:10])
    return Context("clarify", clarification="你想先听哪一个呀？\n" + menu)


def _selection(key, options):
    if key in ("前者", "后者"):
        return options[int(key == "后者")][1] if len(options) == 2 else ""
    if key == "最后一个":
        return options[-1][1]
    label = key.lstrip("第").rstrip("个项种条步").upper()
    if label in _DIGITS:
        label = str(_DIGITS.index(label)+1)
    for pos, (n, text) in enumerate(options, 1):
        if str(n) == label or (not str(n).isdigit() and str(pos) == label):
            return text
    return ""


def analyze(question, history):
    q = question.strip()
    plain = q.rstrip("。!！?？~～ ")
    if _SWITCH.match(q):
        return Context("switch", "话题已经切换。只回应本轮新内容，不接着讨论上一个话题。")
    if brief_reaction(q):
        return Context("brief", "对方可能想收尾，简短停下，不推断对方生气。")
    if not history or not history[-1].get("ai"):
        return Context()
    last = history[-1]["ai"]
    tail = last[-120:]
    if _DEFER.fullmatch(plain):
        options = _choices(last)
        # 只替人选讲解顺序，不替人作现实决定或授权工具。
        if (options and recent_tone(history[-1]) != "friction"
                and re.search(r"聊|讲|学|听|解释|举例|介绍", tail)
                and not re.search(r"删除|购买|支付|转账|下单|提交|发送|上传|执行", tail)):
            return Context("select", "用户让你选讲解顺序，说明先讲哪项，简单展开。", options[0][1])
        return Context("defer", "没有明确的选择，不擅自决定或执行操作。")
    pick = _PICK.fullmatch(plain)
    if pick:
        options = _choices(last)
        if options:
            focus = _selection(pick[1], options)
            if not focus:
                return _ask_choice(options)
            return Context("select", "用户已经选定一项，直接讲这一项，不要重列菜单或让对方再选。", focus)
    if q.isdigit() and re.search(r"选几|几号|多少|答案是|第几个|选哪个|猜.{0,8}数", tail):
        return Context("number", "这是在回答你刚问的问题，把输入当作数字或选项，按上轮约定继续。")
    if challenge(q):
        return Context("review", "对方在追问或质疑上一条回答。对照原问题复核，错了指出错处并更正，没错就换种说法解释依据。指代不明时只问一个与上文有关的问题。不要重新问候或泛泛道歉。")
    if dry_reaction(q):
        return Context("reaction", "短回复可能是调侃、无语或赞叹。结合上轮判断，不擅自当成夸奖，不解释字面含义。上轮答案有误先更正，否则简短接话。")
    if _YES.fullmatch(plain) and re.search(r"还是|哪一?个|哪一?项|选几|哪种", tail):
        options = _choices(last)
        if options:
            return _ask_choice(options)
    if _OFFER.search(tail):
        if _NO.fullmatch(plain):
            return Context("decline", "对方拒绝了刚才的提议。简短收尾，不执行提议，也不要追问。")
        if _YES.fullmatch(plain):
            focus = "按照刚才的提议继续。"
            if re.search(r"陪.{0,6}聊|听你说|陪陪|陪你", tail):
                focus = "用一两句回应刚才已说过的那件事，点出具体细节。不要再问发生了什么，不提建议也不反问。"
            elif re.search(r"生活|日常|打个比方", tail):
                focus = "从一个生活场景讲起，三句话以内，用具体的物品或动作打比方。不要写数学公式、阶乘或代码。"
                return Context("accept", "用户接受了生活化讲解。只讲一个日常生活中的比喻，并说明它和原概念怎样对应。", focus, example=True)
            return Context("accept", "对方接受了上轮的提议，直接兑现，不要再问是否需要。不要假装已调用任何工具。", focus)
    if _NEXT.fullmatch(plain) or _REFERENCE.fullmatch(plain) or (pick and plain.startswith(("第","前者","后者"))):
        return Context("continue", "结合最近的具体问题和上条回答，沿用主题、对象和限制。直接承接或解释用户指的部分，不复读。无法确定指代时只追问缺少的信息。")
    return Context()


def challenge(q):
    return bool(re.fullmatch(
        r"(?:(?:你|云云)?(?:这(?:一)?(?:步|题|里)|第[一二三四五六七八九十\d]{1,3}步|刚才|上次|上面|这个答案|这|回答|你的回答)?"
        r"(?:算错了?|说错了?|写错了?|错了|有问题|不太对|不对|前后矛盾|自相矛盾|没(?:有)?按(?:我的?)?要求(?:回答|写|做)?)|"
        r"(?:请|你)?(?:再|重新)?(?:检查|核对|复核|验算)(?:一下|一遍)?(?:刚才的回答|上一个答案|你的答案)?|"
        r"(?:不对[，, ]*)?(?:难道不|不|应该|答案应该|明明|答案不)是\s*-?\d{1,40}(?:[./]\d{1,20})?|"
        r"你确定(?:没错|是对的)|(?:你)?(?:刚才)?(?:答非所问|没回答我的问题|理解错了))"
        r"[吧啊呀呢吗。！!？?… ]*|"
        r"[?？!！\s]*[?？][?？!！\s]*|(?:啊|嗯|哈|啥)[?？]+|"
        r"(?:你确定吗?|确定吗|真的确定吗|什么意思|啥意思|你在说什么|你在说啥|你认真的?吗?|"
        r"不对劲?|错了|你错了|算错了|你算错了|答非所问|不是这个意思|我不是这个意思|"
        r"再想想|重新算一下|重算|检查一下|再检查一下|(?:不对|错了|算错了)[，, ]*(?:重算|再算一遍|再想想))"
        r"[吧啊呀呢吗。！!？?… ]*", q.strip()))


def dry_reaction(q):
    return bool(re.fullmatch(r"(?:呵呵+|呵|6+|六六六|(?:我)?(?:真|真的)?(?:无语了?|服了)|"
                             r"(?:你)?(?:可)?真(?:有你的|行)|(?:你真是个)?大聪明|就这|笑了|[.。]{3,}|…+)[。！？!?~～ ]*", q.strip()))
