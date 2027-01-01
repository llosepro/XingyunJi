"""中文短反馈回归集。测试上下文、分流和可验证结果，不用模型自评。"""
import json
import unittest
from unittest.mock import AsyncMock, patch

import emotion
import fastapi_server as server
import reply_logic as replies

BAD = [{"user": "你好笨啊", "ai": "主人，呜，被你这么一说，云云有点委屈了喵"}]
MIS = BAD + [{"user": "傻", "ai": "哈哈，主人你这是在夸云云聪明呢，是不是？😊 喵"}]
MATH = [{"user": "17乘以8等于多少", "ai": "17乘以8等于126。"}]
GROUPS = {
    "hurt": "傻 笨 呆 蠢 傻子 好傻啊 怎么这么笨 真蠢 笨死了 你个笨蛋",
    "comfort": "我开玩笑的 逗你的 我刚刚只是开玩笑的 你不笨 你一点也不傻 抱抱 别哭了 对不起啦 摸摸头",
    "support": "我好傻 我太蠢了 我真笨 我很笨 我好累 我不开心 我好难过",
    "neutral": "我不笨 他骂我傻 他说我好笨 笨蛋是什么意思 翻译傻瓜 你好笨，帮我解释递归 这题算错了 我好笨这句话翻译成英文",
    "repair": "？ ? ？？？ 啊？ 嗯？ 啥？ 啥意思 你认真的？ 不是这个意思 呵呵 我服了 无语了",
    "recheck": "你确定？ 不对 错了，重算 再想想 重算 算错了 6 666 我服了 你可真行 大聪明 你真聪明啊",
    "stop": "别说了 打住 算了 闭嘴 不用说了",
}


class Feedback(unittest.IsolatedAsyncioTestCase):
    async def ask(self, q, history):
        req = AsyncMock()
        req.json.return_value = dict(question=q, history=history, mode="auto")
        with patch.object(server, "db", None), patch.object(server.replies, "chat_chunks",
                side_effect=AssertionError("该场景不应额外调用模型")), patch.object(
                server.core, "web_search", side_effect=AssertionError("不应联网")):
            res = await server.api_chat_stream(req)
            data = [json.loads(f[6:]) async for f in res.body_iterator]
            self.assertEqual(data[-1]["type"], "done", data)
            return data[-1]

    async def test_matrix(self):
        for group, cases in GROUPS.items():
            for q in cases.split():
                with self.subTest(q=q, group=group):
                    if group == "repair":
                        self.assertIn("听反", (await self.ask(q, MIS))["answer"])
                    elif group == "stop":
                        self.assertIn("先不说", (await self.ask(q, BAD))["answer"])
                    elif group == "recheck":
                        result = await self.ask(q, MATH)
                        self.assertIn("136", result["answer"])
                        self.assertEqual(result["tool"]["name"], "calculator")
                    else:
                        self.assertEqual(emotion.mood(BAD, q).event, "" if group == "neutral" else group)

    async def test_dialogue(self):
        h = []
        for q in ("你好笨啊", "傻", "？", "我开玩笑的"):
            d = await self.ask(q, h)
            h.append(dict(user=q, ai=d["answer"]))
        self.assertIn("委屈", h[1]["ai"])
        self.assertIn("会错意", h[2]["ai"])
        self.assertNotIn("夸", h[1]["ai"])
        self.assertNotIn("生气", h[3]["ai"])

    async def test_context_boundaries(self):
        for h in ([], [{"user":"我好笨"}], BAD+[{"user":"换个话题"}],
                  [dict(BAD[0],created_at=1)]):
            self.assertEqual(emotion.mood(h, "傻").event, "")
        self.assertEqual(emotion.mood(BAD+[dict(user="傻")], "").level, -2)
        correct = [dict(MATH[0], ai="17 × 8 = 136")]
        self.assertEqual((await self.ask("你真聪明啊", correct))["mood"], "开心")
        self.assertEqual((await self.ask("你真聪明啊", MATH))["mood"], "平静")
        self.assertNotEqual(replies.context_hint("？", MATH), "")
        self.assertFalse(replies.context_hint("？", []))
        self.assertFalse(replies.context_hint("为什么 C++ 要用引用？", BAD))

    async def test_same_word_different_context(self):
        number = [{"user":"猜个数", "ai":"你选几？"}]
        offer = [{"user":"今天有点难过", "ai":"要云云陪你聊聊吗？"}]
        self.assertIn("数字或选项", replies.context_hint("6", number))
        self.assertIn("接受", replies.context_hint("嗯", offer))
        self.assertFalse(replies.context_hint("嗯", BAD))
        self.assertIn("会错意", (await self.ask("我说的是他", BAD))["answer"])
        self.assertNotIn("帮忙", (await self.ask("不是这个意思", BAD))["answer"])
