"""自动调度离线回归，不依赖本机模型服务。"""
import io
import json
import unittest
from search_fixtures import pages
from unittest.mock import AsyncMock, patch

import fastapi_server as server
import proxy_server as core


class Routing(unittest.TestCase):
    def choose(self, question, previous=None, **options):
        history = [{"user": "上一条消息", "ai": "先前回答", "model": previous}] if previous else []
        return core.pick_model("auto", dict(question=question, history=history, **options))

    @patch.object(core, "_classify", side_effect=AssertionError("不应调用分类器"))
    def test_direct(self, classifier):
        for q in ("计算机是什么", "介绍下C++", "分析一下今天的心情", "什么是死锁",
                  "我今天写代码好累", "我不想写代码了", "今天的天气怎么样", "你好",
                  "不用深度思考", "什么是时间复杂度", "讲讲动态规划"):
            with self.subTest(q=q):
                self.assertEqual(self.choose(q, core.MODEL), core.FAST_MODEL)
        for q in ("帮我写个贪吃蛇", "帮我写一段代码", "帮我写一个二分查找算法",
                  "二分查找的时间复杂度是多少", "出现了死锁，怎么排查", "请证明勾股定理",
                  "这道题我不会", "请深度思考", "int main() { return 0; }"):
            with self.subTest(q=q):
                self.assertEqual(self.choose(q, core.FAST_MODEL), core.MODEL)

    def test_manual(self):
        self.assertEqual(core.pick_model("local", {"question": "晚上好"}), core.MODEL)
        self.assertEqual(self.choose("写个程序", model="fast"), core.FAST_MODEL)
        self.assertEqual(self.choose("晚上好", model="r1"), core.MODEL)

    def test_followup_and_reset(self):
        for q in ("继续", "接着讲", "为什么？", "下一步呢", "换个思路", "详细一点"):
            self.assertEqual(self.choose(q, core.MODEL), core.MODEL)
            self.assertEqual(self.choose(q, core.FAST_MODEL), core.FAST_MODEL)
        self.assertEqual(self.choose("继续"), core.FAST_MODEL)
        history = [{"user": "帮我写个贪吃蛇"}, {"user": "继续"}]
        self.assertEqual(core.pick_model("auto", dict(question="继续", history=history)), core.MODEL)
        history.append({"user": "你好", "model": core.FAST_MODEL})
        self.assertEqual(core.pick_model("auto", dict(question="继续", history=history)), core.FAST_MODEL)

    def test_classifier_and_context(self):
        for label, expected in (("DEEP", core.MODEL), ("FAST", core.FAST_MODEL), ("其他", core.FAST_MODEL)):
            raw = io.BytesIO(json.dumps({"response": label}).encode())
            with patch("urllib.request.urlopen", return_value=raw) as call:
                self.assertEqual(self.choose("帮我看看这个", core.FAST_MODEL), expected)
                payload = json.loads(call.call_args.args[0].data)
                self.assertEqual(payload["model"], core.FAST_MODEL)
                self.assertEqual(json.loads(payload["prompt"])["history"][0]["ai"], "先前回答")
                self.assertEqual(call.call_args.kwargs["timeout"], 4)

    @patch("urllib.request.urlopen", side_effect=TimeoutError())
    def test_timeout(self, urlopen):
        self.assertEqual(self.choose("帮我看看这个", core.MODEL), core.MODEL)
        self.assertEqual(self.choose("帮我看看这个"), core.FAST_MODEL)


class RoutingStream(unittest.IsolatedAsyncioTestCase):
    async def test_sent_model_is_saved_and_displayed(self):
        req = AsyncMock()
        req.json.return_value = {"conv_id": "a", "question": "帮我看看这个", "history": []}
        with patch.object(server, "db") as db, patch.object(server.intent_router, "classify", return_value={"source":"direct", "deep":True, "follow":False}), \
             patch.object(server.replies, "chat_chunks", return_value=["回答"]) as send:
            db.get_conversation.return_value = {}
            resp = await server.api_chat_stream(req)
            events = [json.loads(chunk[6:]) async for chunk in resp.body_iterator]
            self.assertIn("判断问题难度", events[0]["content"])
            self.assertEqual(send.call_args.args[2], core.MODEL)
            self.assertEqual(db.save_turn.call_args.args[4], core.MODEL)
            self.assertEqual(events[-1]["model"], core.MODEL)


class UncertainReply(unittest.IsolatedAsyncioTestCase):
    async def ask(self, outputs, **opts):
        req = AsyncMock()
        req.json.return_value = dict({"question":"你好", "conv_id":"a", "history":[]}, **opts)
        with patch.object(server, "db") as db, patch.object(server.replies, "chat_chunks", side_effect=outputs) as send:
            db.get_conversation.return_value = {"persona_note":"固定回复结尾：喵"}
            response = await server.api_chat_stream(req)
            events = [json.loads(chunk[6:]) async for chunk in response.body_iterator]
            return events, send, db

    async def test_recheck(self):
        for draft in ([], ["[[NEED_", "R1]]"], ["抱歉，云云不能理解您的意思。我们可以换个方式吗？"],
                      ["<think>草稿</think>我不", "知道怎么回答"], ["不太确定。"]):
            with self.subTest(draft=draft):
                events, send, db = await self.ask([draft, ["<think>思考</think>想好了。"]],
                    history=[{"user":"前文", "ai":"之前的回复"}])
                self.assertEqual([c.args[2] for c in send.call_args_list],[core.FAST_MODEL,core.MODEL])
                self.assertIn("前文", str(send.call_args.args[1]))
                self.assertNotIn("NEED_R1", str(send.call_args.args[1]))
                self.assertNotIn("草稿",str(events))
                self.assertEqual([e["content"] for e in events if e["type"]=="token"], ["想好了。"])
                self.assertEqual(events[-1]["answer"],"想好了喵")
                self.assertEqual(events[-1]["model"],core.MODEL)
                db.save_turn.assert_called_once()
                self.assertEqual(db.save_turn.call_args.args[2:5],("想好了喵","思考",core.MODEL))

    async def test_single_attempt(self):
        for opts, answer in (({"model":"fast"},"不知道"), ({"question":"不用深度思考"},"不知道"),
                             ({"mode":"local"},"不知道"), ({"question":"翻译这句话"},"我不知道"),
                             ({}, "今天天气不错。"), ({}, "“我不知道”是常见说法。")):
            events, send, db = await self.ask([[answer]], **opts)
            self.assertEqual(events[-1]["type"],"done")
            send.assert_called_once()

    async def test_reuse_search(self):
        with patch.object(core,"web_search",return_value=pages("天气","检索资料")) as web:
            events, send, db = await self.ask([["我不清楚"],["目前无法核实。"]],question="明天天气怎么样")
            web.assert_called_once()
            self.assertIn("检索资料",send.call_args.args[1][-1]["content"])
            self.assertEqual(send.call_count,2)
            self.assertEqual(events[-1]["model"],core.MODEL)

    async def test_no_empty_turn(self):
        events, send, db = await self.ask([["不知道"],[]])
        self.assertEqual(events[-1]["type"],"error")
        db.save_turn.assert_not_called()

    def test_long_reply_still_streams(self):
        consumed = []
        def chunks():
            for _ in range(100):
                consumed.append(1)
                yield "answer", "字"
        stream = server.replies.probe_fast(chunks(), "你好")
        self.assertLess(len(consumed), 100)
        self.assertEqual("".join(t for _, t in stream), "字" * 100)
