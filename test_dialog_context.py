"""语境分析单元测试和隔离的流式对话测试。"""
import json
import unittest
from unittest.mock import patch, AsyncMock

import dialog_context as context
import fastapi_server as server
import intent_router as router


def turns(reply, question="讲讲编程", **extra):
    return [dict(user=question, ai=reply, **extra)]


class Interpretation(unittest.TestCase):
    def test_same_word(self):
        for ai, kind in [("想让云云陪你聊聊吗？", "accept"), ("想学递归还是循环？", "clarify"),
                         ("嗯，听见了。", ""), ("要不要举个例子？", "accept")]:
            self.assertEqual(context.analyze("嗯", turns(ai)).kind, kind)
        self.assertEqual(context.analyze("不了", turns("还要继续吗？")).kind, "decline")
        self.assertEqual(context.analyze("6", turns("你选几？")).kind, "number")
        self.assertEqual(context.analyze("6", turns("计算结果是 7")).kind, "reaction")

    def test_options(self):
        for ai, q, label in [("你想先学递归还是循环？","后者","循环"),
                             ("你想先聊 C++ 还是 Python？","前者","C++"),
                             ("1. 栈\n2. 队列","第二个","队列"),
                             ("A、图\nB、树","B","树"),
                             ("1. 链表\n2. 递归\n3. 栈","最后一个","栈")]:
            self.assertEqual(context.analyze(q, turns(ai)).focus, label)
        self.assertFalse(context.analyze("后者",turns("我觉得还是先休息吧。")).focus)

    def test_new_topic(self):
        h = turns("昨天的天气", "上海天气")
        self.assertFalse(context.window(h, "换个话题，讲讲链表"))
        self.assertFalse(context.window(h+turns("好呀", "换个话题"), "继续"))
        self.assertEqual(context.window(h+turns("后进先出", "换个话题，讲讲栈"), "它怎么用？")[0]["ai"], "后进先出")
        self.assertFalse(context.analyze("然后呢", []).kind)

    def test_no_extra_classifier(self):
        with patch.object(router,"classify",side_effect=AssertionError("unexpected classifier")):
            for q in ("然后呢","它怎么用？","这一步为什么","后者","嗯","不了","你确定？"):
                h = turns("你要继续吗？", "上海天气")
                p = router.plan("auto", dict(question=q,history=h), q)
                self.assertNotEqual(p.source,"web")
            h = turns("晴", "上海天气")
            self.assertEqual(router.plan("auto", dict(question="那递归呢",history=h), "那递归呢").source, "knowledge")

    def test_routing(self):
        h = turns("要讲栈还是队列？",model=server.core.MODEL)
        for model in ("fast","deep",""):
            plan = router.plan("auto",dict(question="后者",history=h,model=model),"后者")
            self.assertEqual(plan.model, server.core.FAST_MODEL if model=="fast" else server.core.MODEL)
        self.assertEqual(router.plan("rag",dict(question="第二个",history=h),"第二个").source, "knowledge")


class Stream(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(server, "db", None))
        self.enterContext(patch.object(server.core, "web_search", side_effect=AssertionError("unexpected web")))
        self.chat = self.enterContext(patch.object(server.replies, "chat_chunks", return_value=["这里讲队列。"]))

    async def ask(self,q,h):
        req = AsyncMock()
        req.json.return_value = dict(question=q, history=h, summary="旧摘要",mode="auto")
        res = await server.api_chat_stream(req)
        events = [json.loads(line[6:]) async for line in res.body_iterator]
        self.assertEqual(events[-1]["type"], "done", events)
        return events[-1]["answer"]

    async def test_clarify_then_pick(self):
        h = turns("你想先学栈还是队列？")
        reply = await self.ask("嗯",h)
        self.chat.assert_not_called()
        self.assertIn("2. 队列", reply)
        await self.ask("2",h+turns(reply,"嗯"))
        self.assertIn("「队列」",self.chat.call_args.args[1][-1]["content"])

    async def test_no_old_topic(self):
        with patch.object(router,"classify", return_value=None):
            await self.ask("换个话题，讲个笑话",turns("旧回复","旧问题"))
        messages = str(self.chat.call_args.args[1])
        for old in ("旧问题","旧回复","旧摘要"):
            self.assertNotIn(old, messages)

    async def test_decline(self):
        self.assertIn("先不", await self.ask("不了", turns("要不要举例？")))
        self.chat.assert_not_called()

    async def test_example_reuses_topic_not_acknowledgement(self):
        rows = [(1, {"file":"基础.md","text":"栈后进先出"})]
        with patch.object(server.core.rag,"search",return_value=rows) as search:
            await self.ask("嗯", turns("要不要举个日常例子？", "讲讲栈"))
            search.assert_called_once_with("栈", top_k=3)
            current = self.chat.call_args.args[1][-1]["content"]
            self.assertIn("栈后进先出", current)
            self.assertIn("生活场景", current)
