"""离线回归，所有数据库、模型和搜索请求使用替身。"""
import json
import io
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import db
import fastapi_server as server
import reply_logic as replies


SET = "以后每次给我的回复结尾添加一个喵"


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def ask(self, question, cid="a", mode="auto", history=None):
        req = AsyncMock()
        req.json.return_value = dict(question=question, conv_id=cid, mode=mode,
                                     history=history or [])
        response = await server.api_chat_stream(req)
        events = [json.loads(chunk[6:]) async for chunk in response.body_iterator]
        self.assertEqual(events[-1]["type"], "done", events)
        return events[-1]

    def setUp(self):
        self.enterContext(patch.object(server.intent_router, 'classify', return_value=None))
        self.notes = {}
        store = self.enterContext(patch.object(server, "db"))
        store.get_conversation.side_effect = lambda cid: {
            "persona_note": self.notes.get(cid), "updated_at": 1}

        def save(cid, question, answer, thinking, model, title, note):
            if note is not None:
                self.notes[cid] = note
        store.save_turn.side_effect = save
        self.store = store
        self.model = self.enterContext(patch.object(replies, "chat_chunks", return_value=["收到。"]))

    async def test_screenshot(self):
        result = await self.ask(SET, history=[dict(user="你现在会什么", ai="我会C++")])
        self.assertEqual(result["answer"], "好的，云云记住了喵")
        self.model.assert_not_called()
        self.assertEqual((await self.ask("你好"))["answer"], "收到喵")
        self.assertEqual((await self.ask("你好", "b"))["answer"], "收到。")
        self.assertTrue((await self.ask("结尾改成“汪”"))["answer"].endswith("汪"))
        await self.ask("以后不用加汪了")
        self.assertEqual((await self.ask("你好", history=[dict(user=SET, ai="好")]))["answer"], "收到。")

    async def test_combined_preference(self):
        q = "请叫我主人，然后在你每句话后面加个喵在结束"
        self.assertEqual((await self.ask(q))["answer"], "主人，好的，云云记住了喵")
        self.model.return_value = ["喵 主人，今天真好。", "你呢喵喵？"]
        self.assertEqual((await self.ask("你好"))["answer"], "主人，今天真好喵。你呢喵？")
        await self.ask("以后不用加喵了")
        self.model.return_value = ["好。"]
        self.assertEqual((await self.ask("你好"))["answer"], "好。")
        self.assertIn("主人", self.model.call_args.args[1][0]["content"])
        self.assertEqual(replies.format_reply('{"x":1}', replies.preference_command(q)), '{"x":1}')

    async def test_hurt_and_recovery(self):
        history = [dict(user="请叫我主人，然后在你每句话后面加个喵在结束",
                        ai="喵 主人，有什么可以帮您的？")]
        answer = (await self.ask("你好笨", history=history))["answer"]
        self.assertEqual(answer, "主人，呜，有点委屈喵。刚才云云把“喵”放反了，应该放在句尾喵")
        history.append(dict(user="你好笨", ai=answer))
        for text in ("你好笨", "你怎么这么笨啊", "小笨蛋", "你这个废物"):
            answer = (await self.ask(text, history=history))["answer"]
            self.assertTrue(answer.startswith("主人，") and answer.endswith("喵"))
            self.assertNotIn("帮您", answer)
            self.assertNotEqual(answer, history[-1]["ai"])
            history.append(dict(user=text, ai=answer))
        self.model.assert_not_called()
        self.assertNotIn("主人", (await self.ask("你好笨", "b"))["answer"])
        for q in ("我好笨", "他说你好笨", "你好笨，帮我解释递归", "你这题算错了", "你好", "笨蛋是什么意思"):
            self.assertIsNone(replies.acknowledge(None, replies.Preferences(), [], q))
        self.assertIn("自责", replies.casual_style("我好笨"))

    async def test_direct_insult_without_pronoun(self):
        first = await self.ask("傻逼吧")
        self.assertIn("云云有点委屈", first["answer"])
        self.assertIsNone(first["model"])
        self.assertEqual(self.store.save_turn.call_args.args[2], first["answer"])
        for q in ("你是不是傻逼啊？", "云云，你个傻逼", "傻B吧", "傻比吧", "SB！"):
            self.assertIn("云云", (await self.ask(q))["answer"])
        self.model.assert_not_called()
        for q in ("我真是傻逼", "他说我傻逼吧", "傻逼是什么意思", "傻逼吧，代码写错了", "SB是什么缩写", "垃圾分类"):
            self.assertIsNone(replies.acknowledge(None, replies.Preferences(), [], q))

    async def test_self_name(self):
        self.model.return_value = ["我", "觉得可以。交给我", "吧！"]
        result = await self.ask("好呀")
        self.assertEqual(result["answer"], "云云觉得可以。交给云云吧！")
        self.assertIn(replies.SELF_RULE, self.model.call_args.args[1][0]["content"])
        self.assertEqual(self.store.save_turn.call_args.args[2], result["answer"])

    def test_protected_voice(self):
        def speak(text, q="你好"):
            return "".join(t for _, t in replies.self_named_chunks((("answer", c) for c in text), q))
        self.assertEqual(speak("我叫云云。我的建议是“我很开心”，我来讲。"),
                         "名字是云云。云云的建议是“我很开心”，云云来讲。")
        for text in ('`我`', '```py\nprint("我")\n```', '{"a":"我"}', '自我介绍，我国，我们', '> 我喜欢你'):
            self.assertEqual(speak(text), text)
        self.assertEqual(speak("我爱家乡", "帮我写篇作文"), "我爱家乡")
        self.assertEqual(speak("我想你", "翻译 I miss you"), "我想你")

    async def test_old_history(self):
        result = await self.ask("继续", history=[dict(user=SET, ai="重复能力介绍")])
        self.assertEqual(result["answer"], "收到喵")
        self.assertNotIn("重复能力介绍", str(self.model.call_args))

    async def test_modes(self):
        with patch.object(server.core.rag, "search", return_value=[]), \
             patch.object(server.core, "web_search", return_value="参考"):
            for mode in ["rag", "search", "local", "auto"]:
                await self.ask("继续讲", mode=mode, history=[dict(user="递归", ai="函数调用自己")])
                msgs = self.model.call_args.args[1]
                self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
                self.assertTrue(msgs[-1]["content"].endswith("继续讲"))

    async def test_save_failure(self):
        self.store.save_turn.side_effect = RuntimeError("模拟失败")
        self.assertFalse((await self.ask("你好"))["saved"])

    async def test_reflect(self):
        self.notes["a"] = "固定回复结尾：喵"
        self.store.recent_for_reflection.return_value = [dict(role="user", content="我是学生"),
                                                 dict(role="assistant", content="不应参与总结")]
        with patch.object(server.core, "ollama_generate", return_value=json.dumps(
                {"response": "【记忆总结】学生\n【本任务性格】叫用户队长"}).encode()) as generate:
            await server.api_conversation_reflect("a")
            self.assertNotIn("不应参与总结", generate.call_args.args[0])
            fields = self.store.update_conversation.call_args.kwargs
            self.assertEqual(fields["expected_updated_at"], 1)
            self.assertEqual(fields["persona_note"], "叫用户队长\n固定回复结尾：喵")

    def test_rules(self):
        for q in ("这次结尾加喵", "结尾加喵是什么意思", "如何在回复结尾加喵？", "结尾不好"):
            self.assertIsNone(replies.ending_command(q))
        self.assertEqual(replies.ending_command("以后回复结尾不要加喵了"), "")
        self.assertEqual(replies.finish_answer("好喵！", "喵"), "好喵")
        self.assertEqual(replies.finish_answer('{"n":1}', "喵"), '{"n":1}')

    def test_transaction(self):
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value.execute.side_effect = [1, RuntimeError()]
        with patch.object(db, "get_conn", return_value=conn), self.assertRaises(RuntimeError):
            db.save_turn("a", "问", "答", None, None, "标题", None)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()


class StreamTests(unittest.TestCase):
    def test_sentence_stream(self):
        prefs = replies.Preferences("主人", "喵", True)
        chunks = [("thinking", "想法"), ("answer", "喵 "), ("answer", "主人，好。你"), ("answer", "呢？")]
        self.assertEqual(list(replies.decorated_chunks(chunks, prefs)),
                         [("thinking", "想法"), ("answer", "主人，好喵。"), ("answer", "你呢喵？")])

    def test_protocol(self):
        rows = [{"message": {"thinking": "片段"}}, {"message": {"content": "回答"}, "done": True}]
        data = "\n".join(map(json.dumps, rows)).encode()
        with patch("urllib.request.urlopen", return_value=io.BytesIO(data)):
            chunks = replies.chat_chunks("http://localhost/api/chat", [], "model", None)
            self.assertEqual(list(server.core.split_think(chunks)),
                             [("thinking", "片段"), ("answer", "回答")])

    def test_incomplete(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"done":false}')):
            with self.assertRaises(RuntimeError):
                list(replies.chat_chunks("http://localhost/api/chat", [], "model", None))
