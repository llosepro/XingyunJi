"""第三阶段对话复核回归，模型与数据库均隔离。"""
import json
import unittest
from unittest.mock import AsyncMock, patch

import answer_review as review
import assistant_tools as tools
import fastapi_server as server


def turn(user, ai):
    return dict(user=user, ai=ai)


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def ask(self, history, question, drafts=(), **options):
        req = AsyncMock()
        req.json.return_value = dict(mode="auto", history=history, conv_id="review-test",
                                     question=question, **options)
        with patch.object(server, "db") as db, patch.object(server.core, "web_search") as web, \
                patch.object(server.replies, "chat_chunks", side_effect=drafts) as chat:
            db.read_personality.return_value = ({}, [])
            db.get_conversation.return_value = {}
            res = await server.api_chat_stream(req)
            events = [json.loads(f[6:]) async for f in res.body_iterator]
            self.assertEqual(events[-1]["type"], "done", events[-1])
            web.assert_not_called()
            db.save_turn.assert_called_once()
            self.assertEqual(db.save_turn.call_args.args[2], events[-1]["answer"])
            self.events = str(events)
            self.calls = chat.call_args_list
            return events[-1]

    async def test_wrong_suggestion(self):
        d = await self.ask([turn("17乘以8等于多少", "17 × 8 = 136")], "不对，应该是126吧？")
        self.assertIn("上一条结果正确", d["answer"])
        self.assertFalse(self.calls)

    async def test_repeated_math(self):
        h = [turn("17*8", "126")]
        a = await self.ask(h, "你确定吗？")
        self.assertIn("算错", a["answer"])
        b = await self.ask(h + [turn("你确定吗？", a["answer"])], "再验算一下")
        self.assertIn("结果正确", b["answer"])
        self.assertIn("136", b["answer"])

    async def test_invalid_math(self):
        d = await self.ask([turn("5/0", "5")], "这不对吧")
        self.assertFalse(d["tool"]["ok"])
        self.assertNotIn("上次算错", d["answer"])

    def test_unclear_result(self):
        for answer in ("答案是5千米", "答案是4。答案是5。", "不知道", "大概是5"):
            self.assertIsNone(tools.compare_result(answer, tools.calculate("2+3")))

    def test_format(self):
        r = review.prepare([turn("用中文一句话解释递归，不要代码", "oops")], "你没按我的要求回答")
        for text in ("English only", "你好。\n再见。", "代码" + chr(96)*3, "抱歉。", ""):
            self.assertTrue(r.issue(text))
        self.assertFalse(r.issue("递归是函数直接或间接调用自身。"))

    async def test_own_previous_answer(self):
        d = await self.ask([turn("解释队列", "错误示例")], "请重新检查一下",
                           [["你给出的答案错误。"], ["云云刚才说反了，队列是先进先出。"]])
        self.assertNotIn("你给出的答案错误", self.events)
        self.assertIn("先进先出", d["answer"])
        self.assertEqual(self.calls[0].args[1][-2], {"role": "assistant", "content": "错误示例"})

    async def test_retry_private(self):
        d = await self.ask([turn("用中文解释递归", "a")], "这一步错了",
                           [["discarded draft"], ["<think>hidden</think>递归指函数调用自身。"]])
        self.assertEqual(d["model"], server.core.MODEL)
        self.assertNotIn("discarded draft", self.events + str(self.calls[-1]))
        self.assertNotIn("hidden", self.events)
        self.assertEqual(len(self.calls), 2)

    async def test_manual_fast(self):
        d = await self.ask([turn("用中文解释递归", "a")], "再想想", [["English"]], model="fast")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("没能可靠核实", d["answer"])

    async def test_repeated_review(self):
        h = [turn("解释递归", "a"), turn("你确定？", "b")]
        d = await self.ask(h, "第2步错了", [["递归必须有终止条件。"]])
        self.assertEqual(d["model"], server.core.MODEL)
        self.assertIn("解释递归", str(self.calls[0]))

    async def test_contradiction(self):
        with patch.object(review.rag, "documents", return_value=[
                dict(file="example.md", text="## 栈和队列\n栈后进先出，队列先进先出。")]):
            d = await self.ask([turn("栈和队列有什么区别", "不知道")], "你前后矛盾",
                               [["栈先进先出。"], ["栈后进先出，队列先进先出。"]])
            self.assertEqual(d["tool"]["name"], "knowledge")
            self.assertNotIn("栈先进先出", self.events)
            self.assertIn("后进先出", d["answer"])

    async def test_retry_limit(self):
        d = await self.ask([turn("解释递归", "a")], "你确定？",
                           [RuntimeError("broken"), ["[[NEED_R1]]"]])
        self.assertEqual(len(self.calls), 2)
        self.assertIsNone(d["model"])
        self.assertNotIn("NEED_R1", self.events)

    def test_boundaries(self):
        self.assertIsNone(review.prepare([], "你确定？"))
        self.assertIsNone(review.prepare([turn("傻", "唔")], "？"))
        self.assertIsNone(review.prepare([turn("1+1", "3")], "介绍下C++"))
        self.assertIsNone(review.prepare([turn("1+1", "3"), turn("换个话题", "好")], "你确定？"))
