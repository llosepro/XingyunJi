"""第一阶段测试不连接真实搜索服务，不写用户数据库。"""
import io
import json
import unittest
from search_fixtures import pages
from unittest.mock import AsyncMock, patch

import intent_router as router
import fastapi_server as server


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.classify = self.enterContext(patch.object(router, "classify", return_value=None))

    def choose(self, question, previous=(), mode="auto", **extra):
        history = [{"user": q, "ai": "这段回答不能发给搜索服务"} for q in previous]
        data = dict(question=question, history=history, **extra)
        return router.plan(mode, data, question, router.replies.casual_style(question))

    def test_market_chain(self):
        topic = "今天的虚拟币市场有什么动静吗"
        self.assertEqual(self.choose(topic).source, "web")
        history = [topic, "联网搜索看看"]
        self.assertEqual(self.choose(history[-1], history[:1]).query, topic)
        for coin in ("狗狗币", "以太坊", "BTC"):
            q = f"那{coin}呢？"
            p = self.choose(q, history)
            self.assertEqual((p.source, p.query), ("web", coin + " 今日行情及最新动态"))
            history.append(q)
        self.assertEqual(self.choose("再搜一下", history).query, p.query)
        self.classify.assert_not_called()

    def test_clear_requests(self):
        for q in ("今天天气真好", "什么是比特币", "解释比特币行情是什么意思", "你好", "不用联网，今天天气怎么样"):
            self.assertEqual(self.choose(q).source, "direct", q)
        self.assertEqual(self.choose("这场比赛结果出来了吗").source, "web")
        self.assertEqual(self.choose("你能联网搜索吗").source, "direct")
        self.assertEqual(self.choose("分析下今天的虚拟币市场").model, router.core.MODEL)
        self.assertEqual(self.choose("分析下今天的虚拟币市场", model="fast").model, router.core.FAST_MODEL)
        self.assertEqual(self.choose("什么是二叉树").source, "knowledge")
        self.assertEqual(self.choose("联网搜索看看").source, "clarify")
        self.assertEqual(self.choose("查一下", ["我的密码是example"]).source, "clarify")
        self.assertEqual(self.choose("帮我搜一下我的手机号").source, "clarify")
        self.assertEqual(self.choose("今天的新闻", mode="rag").source, "knowledge")
        self.assertEqual(self.choose("今天天气", mode="local").source, "direct")
        self.assertEqual(self.choose("明天呢", ["上海今天天气怎么样"]).query, "明天上海天气怎么样")
        self.classify.assert_not_called()

    def test_decision(self):
        self.classify.return_value = dict(source="web", deep=True, follow=False)
        p = self.choose("这场比赛谁更有胜算")
        self.assertEqual((p.source, p.model), ("web", router.core.MODEL))
        self.assertEqual(self.choose("这场比赛谁更有胜算", model="fast").model, router.core.FAST_MODEL)
        self.assertEqual(self.choose("不要联网，这场比赛谁更有胜算").source, "direct")
        self.classify.return_value = dict(source="knowledge", deep=False, follow=False)
        self.assertEqual(self.choose("链式存储有什么优点").source, "knowledge")

    def test_no_unrelated_history_in_search(self):
        self.classify.return_value = dict(source="web", deep=False, follow=True)
        q = "周末去西湖需要预约吗"
        self.assertEqual(self.choose(q, ["今天上海天气怎么样"]).query, q)
        self.assertEqual(self.choose("那故宫呢", ["家里有三个人"]).query, "那故宫呢")

    def test_offline(self):
        self.assertEqual(self.choose("线程和进程有什么区别").source, "knowledge")
        self.assertEqual(self.choose("你觉得这句话通顺吗").source, "direct")


class Classifier(unittest.TestCase):
    def test_local_labels(self):
        for code, source, deep, follow in (("A","direct",False,False), ("H","web",True,True),
                                            ("B","knowledge",False,False), ("F","web",True,False)):
            raw = io.BytesIO(json.dumps({"response":code}).encode())
            with patch("urllib.request.urlopen", return_value=raw) as call:
                self.assertEqual(router.classify("问题", []), dict(source=source,deep=deep,follow=follow))
                self.assertEqual(json.loads(call.call_args.args[0].data)["options"]["num_predict"],2)

    def test_validation(self):
        for payload in ['{}', 'null', 'oops', '{"source":"shell","deep":false,"follow":false}',
                        '{"source":"web","deep":"false","follow":false}']:
            with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps({"response":payload}).encode())):
                self.assertIsNone(router.classify("问题", []))
        with patch("urllib.request.urlopen", side_effect=TimeoutError()):
            self.assertIsNone(router.classify("问题", []))


class Chat(unittest.IsolatedAsyncioTestCase):
    async def test_search_follow_up(self):
        q = "今天的虚拟币市场有什么动静吗"
        request = AsyncMock()
        request.json.return_value = dict(question="联网搜索看看", history=[dict(user=q, ai="不确定")])
        for result in (pages(), None, []):
            with patch.object(server.core, "web_search", return_value=result) as search, \
                 patch.object(server.replies, "chat_chunks", return_value=["分析结果"]) as chat:
                response = await server.api_chat_stream(request)
                events = [json.loads(chunk[6:]) async for chunk in response.body_iterator]
                self.assertEqual(search.call_args_list[0].args, (q,))
                self.assertEqual(search.call_count, 3 if result == [] else 1)
                self.assertEqual(events[-1]["type"], "done")
                if result:
                    self.assertIn(q, chat.call_args.args[1][-1]["content"])
                else:
                    chat.assert_not_called()
                    self.assertIn("无法核实", events[-1]["answer"])
