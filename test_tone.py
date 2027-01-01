"""对比同一短句在不同情境下的结果，验证流式输出与任务重放。"""
import json
import unittest
from unittest.mock import AsyncMock, patch

import dialog_context
import emotion
import fastapi_server as server

FAIL = [{"user":"我都说了不对", "ai":"云云还是没理解。"}]
GOOD = [{"user":"谢谢，终于跑通了", "ai":"太好了！"}]
HURT = [{"user":"你好笨啊", "ai":"有点委屈"}]


class ToneTests(unittest.TestCase):
    def test_contrast(self):
        for word in ("你真聪明啊", "你可真行", "你真厉害", "你真棒"):
            self.assertEqual(emotion.mood(FAIL, word).event, "irony")
            self.assertEqual(emotion.mood(GOOD, word).event, "praise")
        self.assertEqual(emotion.mood([], "你可真行").event, "ambiguous")
        self.assertEqual(emotion.mood([], "你真聪明🙄").event, "irony")

    def test_play(self):
        for word in ("傻😂", "哈哈小笨蛋", "你真笨哈哈", "笨蛋🤣"):
            self.assertEqual(emotion.mood([], word).event, "tease", word)
        for word in ("哈哈逗你的", "开玩笑的😂", "对不起啊"):
            self.assertEqual(emotion.mood(HURT, word).event, "comfort")
        self.assertEqual(emotion.mood(HURT, "我说的是他").level, 0)

    def test_not_commands(self):
        for q in ("帮我翻译你真聪明啊", "他说你真棒", "算了，我想学递归", "随便举个例子", "你真厉害，帮我看看代码"):
            self.assertFalse(emotion.mood(FAIL, q).event, q)
            self.assertNotIn(dialog_context.analyze(q, FAIL).kind, ("brief","defer"))

    def test_delegated_choice(self):
        for phrase in ("随便", "都行", "你决定"):
            decision = dialog_context.analyze(phrase,[dict(ai="先讲栈还是队列？")])
            self.assertEqual(decision.focus, "栈")
            self.assertEqual(dialog_context.analyze(phrase,[dict(ai="要删除还是上传？")]).kind,"defer")
        self.assertEqual(dialog_context.analyze("行行行",FAIL).kind,"brief")

    def test_replay(self):
        for h, q in [(FAIL,"你真聪明啊"),(GOOD,"你真聪明啊"),(HURT,"我说的是他"),
                     ([dict(user="17*8",ai="17*8=126")],"你真聪明啊")]:
            self.assertEqual(emotion.mood(h,q).label,emotion.mood(h+[dict(user=q)],"").label)
        h = HURT + [dict(user="傻")]
        self.assertEqual(emotion.mood(h,"").level, -2)
        self.assertEqual(emotion.mood(h,"嗯").level, -1)
        self.assertEqual(emotion.mood(h+[dict(user="嗯")],"好").level, 0)
        self.assertEqual(emotion.mood([dict(FAIL[0],created_at=1)],"你真聪明啊",1800002).level,1)

    def test_unmodified_answer(self):
        parts = [("answer","刚才把顺序讲反了。"),("answer","应该先拿最上面那个。")]
        self.assertEqual(list(emotion.guard_feedback(parts,"irony")), parts)


class ToneStream(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = self.enterContext(patch.object(server,"db"))
        self.db.read_personality.return_value=({"name":"主人","ending":"喵"},[])
        self.db.get_conversation.return_value={}
        self.chat = self.enterContext(patch.object(server.replies,"chat_chunks",return_value=["谢谢","你的夸奖！"]))
        self.enterContext(patch.object(server.core,"web_search",side_effect=AssertionError("network")))
        self.enterContext(patch.object(server.intent_router,"classify",side_effect=AssertionError("classifier")))

    async def ask(self, q, h):
        req=AsyncMock()
        req.json.return_value=dict(question=q,history=h,mode="auto",conv_id="test")
        response=await server.api_chat_stream(req)
        events=[json.loads(line[6:]) async for line in response.body_iterator]
        self.assertEqual(events[-1]["type"],"done",events)
        return events

    async def test_no_leak(self):
        events=await self.ask("你真聪明啊", FAIL)
        self.assertNotIn("夸奖", str(events))
        self.assertEqual(events[-1]["mood"], "平静")
        self.assertEqual(self.db.save_turn.call_args.args[2], events[-1]["answer"])
        self.assertTrue(events[-1]["answer"].endswith("喵"))

    async def test_pause(self):
        h=[dict(user="今天的事我很难过", ai="想说说吗？")]
        for q in ("算了","不想说了","没事"):
            self.assertNotIn("？",(await self.ask(q,h))[-1]["answer"])
        for q in ("行行行","知道了知道了","好了好了"):
            self.assertIn("打住",(await self.ask(q,FAIL))[-1]["answer"])
        self.chat.assert_not_called()

    async def test_uncertain_tone(self):
        self.chat.return_value = ["[[NEED_", "R1]]"]
        events = await self.ask("你可真行", FAIL)
        self.assertNotIn("NEED_", str(events))
        self.chat.assert_called_once()

    async def test_reopen(self):
        self.db.get_conversation.return_value={"id":"test"}
        self.db.list_messages.return_value=[
            dict(role="user",content="你会做吗"),
            dict(role="assistant",content="云云还是没弄懂。"),
            dict(role="user",content="你真聪明啊"),
            dict(role="assistant",content="云云刚才理解偏了。")]
        self.assertEqual((await server.api_conversation_get("test"))["mood"],"平静")
