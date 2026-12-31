"""第二阶段工具回归测试，不连接外部服务。"""
import json
import unittest
from search_fixtures import pages
from unittest.mock import AsyncMock, MagicMock, patch

import agent
import assistant_tools as tools
import db
import fastapi_server as server
import intent_router as router


class ToolTests(unittest.TestCase):
    def test_calculator(self):
        cases = {"0.1+0.2": "0.3", "（12＋3）×4": "60", "-2^2": "-4",
                 "二": None, "算一下12除以4": "3", "2^-3": "0.125",
                 "2026-12-31": None, "1+2的原理": None, "a+1": None}
        for q, expected in cases.items():
            expr = tools.expression(q)
            if expected is None:
                self.assertIsNone(expr)
            else:
                self.assertEqual(tools.calculate(expr).answer.split(" = ")[1], expected)

    def test_input_limits(self):
        for expr in ("1/0", "2**999999", "1+"*100+"2", "(3**100)**100",
                     "print(2)", "a.b", "2//3", "2**0.5", "1+("):
            self.assertFalse(tools.calculate(expr).ok, expr)
        with self.assertRaises(ValueError):
            agent.execute(router.Plan("unknown", "", "test"), [], "", None, None)

    def test_scope(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [{"content":"新"}, {"content":"旧"}]
        with patch.object(db, "get_conn", return_value=conn):
            self.assertEqual(db.recent_user_messages("abc"), ["旧","新"])
        sql, args = cursor.execute.call_args.args
        self.assertIn("conv_id = %s", sql)
        self.assertIn("role = 'user'", sql)
        self.assertIn("LIMIT 40", sql)
        self.assertEqual(args, ("abc",))
        conn.close.assert_called_once()

    def test_selection(self):
        self.assertIsNone(router._local_tool("我刚才写了个程序"))
        self.assertIsNone(router._local_tool("明天几点下雨"))
        with patch.object(router, "classify", return_value=dict(source="memory",follow=True,deep=False)):
            q = "上回聊过的是什么呀"
            self.assertEqual(router.plan("auto",dict(question=q),q).source, "memory")
            self.assertEqual(router.plan("auto",dict(question="要出门吗"),"要出门吗").source, "direct")


class ChatTools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = self.enterContext(patch.object(server, "db"))
        self.db.get_conversation.return_value = {}
        self.db.recent_user_messages.return_value = []
        self.chat = self.enterContext(patch.object(server.replies,"chat_chunks",return_value=["回答"]))
        self.web = self.enterContext(patch.object(server.core, "web_search", return_value=pages()))

    async def ask(self, q, history=None):
        req = AsyncMock()
        req.json.return_value = {"question":q, "history":history or [], "conv_id":"a"}
        resp = await server.api_chat_stream(req)
        events = [json.loads(frame[6:]) async for frame in resp.body_iterator]
        self.assertEqual(events[-1]["type"], "done", events)
        return events[-1]

    async def test_direct_tools(self):
        result = await self.ask("帮我算一下（12＋3）×4")
        self.assertEqual(result["answer"], "(12+3)*4 = 60")
        self.assertEqual(result["tool"]["name"],"calculator")
        self.assertIsNone(result["model"])
        self.assertFalse((await self.ask("1/0"))["tool"]["ok"])
        clock = await self.ask("现在北京时间几点了？")
        self.assertIn("UTC+0800",clock["answer"])
        self.assertEqual(clock["tool"]["name"],"clock")
        self.assertIn("上一条", (await self.ask("我刚才说了什么", [dict(user="上一条",ai="别带上回答")]))["answer"])
        self.chat.assert_not_called()
        self.web.assert_not_called()

    async def test_followup_math(self):
        result = await self.ask("再乘以3", [dict(user="10+2", ai="错误答案"), dict(user="再减去2", ai="无关")])
        self.assertTrue(result["answer"].endswith("= 30"))
        self.chat.assert_not_called()
        self.web.assert_not_called()

    async def test_memory(self):
        self.db.recent_user_messages.return_value = ["我的专业是计算机科学", "好的"]
        result = await self.ask("你还记得我的专业吗", [dict(user="好的",ai="别带上回答")])
        self.db.recent_user_messages.assert_called_once_with("a")
        self.assertEqual(result["tool"]["name"],"memory")
        prompt = self.chat.call_args.args[1][-1]["content"]
        self.assertIn("计算机科学",prompt)
        self.assertNotIn("别带上回答",prompt)
        self.web.assert_not_called()

    async def test_reuse(self):
        self.chat.side_effect = [["不知道"], ["有资料"]]
        result = await self.ask("今天的虚拟币市场有什么动静吗")
        self.web.assert_called_once()
        self.assertEqual(result["model"],server.core.MODEL)
        self.assertEqual(result["tool"]["name"], "web")
        self.assertIn("有效资料",self.chat.call_args.args[1][-1]["content"])
        self.db.save_turn.assert_called_once()

    async def test_knowledge(self):
        with patch.object(server.core.rag, "search",return_value=[(1,dict(file="数据结构",text="树的节点"))]) as search:
            result = await self.ask("什么是二叉树")
            search.assert_called_once()
            self.assertIn("树的节点",self.chat.call_args.args[1][-1]["content"])
            self.assertTrue(result["tool"]["ok"])
            self.assertEqual(result["tool"]["name"],"knowledge")
        self.web.assert_not_called()
