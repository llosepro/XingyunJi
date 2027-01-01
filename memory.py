"""跨任务共享明确保存的长期资料与称呼、句尾和语气。不共享任务摘要及聊天原文。"""
from dataclasses import dataclass
import re

import reply_logic as replies
import long_memory

_PREFIX = re.compile(r"^(?:请|麻烦)?(?:记住[，, ]*)?(?:以后|今后)?(?:在)?(?:所有|全部|每个|每一个)(?:的)?(?:新)?(?:任务|对话|会话|聊天)(?:中|里)?(?:都)?[，,：: ]*|^(?:全局设置|全局记住|跨任务记住|全局偏好)[，,：: ]*")
_SHOW = re.compile(r"(?:查看|显示|列出|看看)?(?:我的)?(?:跨任务|全局)(?:偏好|设置|记忆)(?:有哪些|是什么)?")
_CLEAR = re.compile(r"(?:清除|清空|忘掉|删除|重置|取消)(?:全部|所有|我的)?(?:跨任务|全局)(?:偏好|设置|记忆)")
_TONES = {
    "活泼": "闲聊时轻快俏皮，适当接梗，不要连发感叹号。",
    "温柔": "语气柔和，先回应对方说的具体感受。",
    "简洁": "优先用一两句话说清重点，除非对方要求展开。",
    "严谨": "表达准确克制，区分确定事实和推测，避免撒娇。",
    "详细": "讲解时分步骤说明，适当举例，日常问候仍然简短。",
}


@dataclass
class Action:
    answer: str
    # 仅提交变更键。None 表示删除该键，不会误覆盖同时更新的其他偏好。
    updates: dict | None = None


def is_control(q):
    if long_memory.parse(q):
        return True
    q = q.strip().rstrip("。！!？?")
    return bool(_PREFIX.match(q) or _SHOW.fullmatch(q) or _CLEAR.fullmatch(q))


def describe(profile):
    items = []
    if profile.get("name"):
        items.append("称呼：" + profile["name"])
    if profile.get("ending"):
        items.append(("每句结尾：" if profile.get("each") else "回复结尾：") + profile["ending"])
    if profile.get("tone") in _TONES:
        items.append("语气：" + profile["tone"])
    return "；".join(items) or "暂无设置"


def control(q, profile):
    operation = long_memory.parse(q, profile)
    if operation:
        return Action(*long_memory.handle(operation, profile))
    q = q.strip().rstrip("。！!？?")
    if _SHOW.fullmatch(q):
        return Action("全局偏好（本机所有任务共用）\n" + describe(profile))
    if _CLEAR.fullmatch(q):
        return Action("已清空全局偏好，当前任务单独设置的风格仍然保留。",
                      dict.fromkeys(("name", "ending", "each", "tone")))
    match = _PREFIX.match(q)
    if not match:
        return None
    part = q[match.end():]
    tone = re.fullmatch(r"(?:用|语气|回复|说话|回答|保持|风格|改成|设为|要|请|都|更|：| )*"
                        r"(活泼|温柔|简洁|严谨|详细)(?:一点|点|一些|的语气|的风格|地)?(?:回复|回答|说话)?", part)
    updates = {}
    if tone:
        updates["tone"] = tone[1]
    elif part in ("取消称呼", "不要昵称", "恢复默认称呼"):
        updates["name"] = None
    elif part in ("取消语气", "恢复默认语气", "恢复默认风格"):
        updates["tone"] = None
    else:
        change = replies.preference_command(part, profile.get("ending"))
        if change and change.name is not None:
            updates["name"] = change.name or None
        if change and change.ending is not None:
            updates["ending"] = change.ending or None
            updates["each"] = change.each if change.ending else None
    if not updates:
        return Action("全局设置支持称呼、句尾和语气。可以说“所有任务都叫我主人”或“全局设置：语气温柔”。")
    return Action("已更新本机所有任务的默认偏好。\n" + describe({**profile, **updates}), updates)


def effective(local, profile):
    # 每轮重新合并，不能把全局默认值写回单个任务，否则清空全局偏好时会残留。
    return replies.Preferences(
        local.name if local.name is not None else profile.get("name"),
        local.ending if local.ending is not None else profile.get("ending"),
        local.each if local.ending is not None else bool(profile.get("each")),
    )


def style(profile, history):
    chosen = _TONES.get(profile.get("tone"), "")
    if chosen:
        return chosen
    # 未设置全局语气时，根据当前任务反复出现的明确反馈调整表达。
    cues = []
    for t in history[-40:]:
        q = t.get("user") or ""
        if re.fullmatch(r"(?:请|再|太长了[，, ]*)?(?:简短|简洁|精简|短)(?:点|一点|一些)[。！!]*|说重点|太啰嗦了", q):
            cues.append("简洁")
        elif re.fullmatch(r"(?:请|再)?(?:讲|说|写|解释)?(?:得)?(?:详细|具体)(?:点|一点|一些)[。！!]*|展开讲讲", q):
            cues.append("详细")
        elif re.fullmatch(r"(?:再|说话|语气)?(温柔|活泼|严谨)(?:点|一点|一些)[。！!]*", q):
            cues.append(re.search("温柔|活泼|严谨", q)[0])
    return _TONES[cues[-1]] if len(cues) >= 2 and cues[-1] == cues[-2] else ""
