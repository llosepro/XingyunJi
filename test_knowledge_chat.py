"""离线回归测试，不访问真实的数据库或 Ollama。"""
import json
from pathlib import Path
import tempfile
import unittest
from search_fixtures import pages
from unittest.mock import AsyncMock, patch

import fastapi_server as server
import rag
import reply_logic


class Knowledge(unittest.TestCase):
    @patch.object(rag, "ollama_embed", side_effect=ConnectionError())
    def test_offline(self, _):
        examples = {
            "什么是指针": "七、指针", "二分查找失败返回什么": "二分查找",
            "为什么0.1+0.2不等于0.3": "浮点数", "进程和线程的区别": "进程和线程",
            "手机打不开电脑网页": "手机打不开", "MySQL 2003": "错误码",
            "Python找不到模块": "虚拟环境 venv", "Git分支合并": "Git 分支",
            "SSE流式输出": "SSE 流式输出", "什么是RAG": "检索增强生成",
            "PATH环境变量": "环境变量 PATH",
        }
        for question, expected in examples.items():
            with self.subTest(q=question):
                self.assertIn(expected, rag.search(question, 1)[0][1]["text"])

    def test_index_reuse_and_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "vectors.json"
            rows = list(rag.documents())[:3]
            path.write_text(json.dumps([dict(rows[0], embedding=[1, 0])]))
            before = path.read_bytes()
            with patch.object(rag, "INDEX_FILE", str(path)), patch.object(rag, "documents", return_value=rows):
                with patch.object(rag, "ollama_embed", side_effect=ConnectionError()), self.assertRaises(ConnectionError):
                    rag.build_index()
                self.assertEqual(before, path.read_bytes())
                with patch.object(rag, "ollama_embed", return_value=[0, 1]) as embed:
                    rag.build_index()
                    self.assertEqual(embed.call_count, 2)
                    self.assertEqual(len(rag.read_vectors()), 3)


class Social(unittest.IsolatedAsyncioTestCase):
    def test_style(self):
        for q in ["在吗", "刚下课", "今天好累", "哈哈哈", "晚安", "终于跑通了", "今天天气真好"]:
            self.assertTrue(reply_logic.casual_style(q), q)
        for q in ["明天天气怎么样", "我好累，帮我分析报错", "介绍一下C++", "今天有什么新闻"]:
            self.assertFalse(reply_logic.casual_style(q), q)
        messages = reply_logic.messages_for("model", "叫我队长", "",
            [{"user": "我下课了", "ai": "累不累？"}], "累死了", reply_logic.casual_style("累死了"))
        self.assertIn("叫我队长", messages[0]["content"])
        self.assertIn("连续追问", messages[0]["content"])
        self.assertEqual(messages[-1]["content"], "累死了")

    async def test_weather(self):
        with patch.object(server.core, "web_search", return_value=pages("天气")) as web, \
             patch.object(reply_logic, "chat_chunks", return_value=["好呀"]) as chat:
            for q in ("今天天气真好", "明天天气怎么样"):
                request = AsyncMock()
                request.json.return_value = {"mode":"auto", "question":q, "history":[]}
                resp = await server.api_chat_stream(request)
                events = [json.loads(chunk[6:]) async for chunk in resp.body_iterator]
                self.assertEqual(events[-1]["type"], "done")
                if q == "今天天气真好":
                    web.assert_not_called()
                    self.assertIn("本轮语气", chat.call_args.args[1][0]["content"])
            web.assert_called_once_with("明天天气怎么样", structured=True)
