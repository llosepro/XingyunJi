"""离线模拟博查返回的数据，覆盖补查、去重和引用核对。"""
from datetime import date, timedelta
import json
import unittest
from unittest.mock import AsyncMock, patch

import fastapi_server as server
import search_agent as search
from search_fixtures import pages


class SearchTests(unittest.TestCase):
    def run_search(self, query, batches):
        with patch.object(search.core, "web_search", side_effect=batches) as web:
            stream = search.run(query)
            progress = []
            try:
                while True:
                    progress.append(next(stream))
            except StopIteration as done:
                return done.value, [call.args[0] for call in web.call_args_list], progress

    def test_dedupe_and_stop(self):
        a, b = pages("比特币")
        dup_url = dict(a, url=a["url"]+"?utm_source=foo", snippet="关于比特币的不同内容，但是指向相同网页。")
        copy = dict(a, url="https://else.example/x")
        res, queries, _ = self.run_search("比特币今日行情", [[a, dup_url, copy], [b]])
        self.assertEqual(len(queries), 2)
        self.assertEqual(len(res.sources), 2)
        self.assertFalse(res.warning)

    def test_compare(self):
        a = pages("比特币")
        b = [dict(x, url=x["url"] + "/eth") for x in pages("以太坊")]
        res, queries, _ = self.run_search("比较比特币和以太坊今天的行情", [a,b])
        self.assertEqual(len(queries),2)
        self.assertIn("以太坊",queries[1])
        self.assertNotIn("比特币",queries[1])
        self.assertIn("以太坊",res.prompt)

    def test_stale_or_invalid(self):
        a, b = pages("比特币")
        old = (date.today()-timedelta(days=60)).isoformat()
        rows = [dict(a,datePublished=old), dict(b,url="javascript:alert(1)"), *pages("足球行情")]
        res, queries, _ = self.run_search("今天比特币行情", [rows]*3)
        self.assertFalse(res.ok)
        self.assertEqual(len(set(queries)),3)
        self.assertFalse(res.sources)

    def test_unknown_time(self):
        res, queries, _ = self.run_search("今天天气", [[dict(p,datePublished="") for p in pages("天气")]]*3)
        self.assertEqual(len(queries),3)
        self.assertIn("无法确认时效",res.warning)

    def test_error_during_supplement(self):
        res, queries, _ = self.run_search("今日币圈行情", [pages()[:1],TimeoutError()])
        self.assertEqual(len(queries),2)
        self.assertTrue(res.sources)
        self.assertIn("补查失败",res.warning)

    def test_unsupported_quotes(self):
        rows = pages("比特币")
        rows[0]["snippet"] += "报价为100美元。"
        res, _, _ = self.run_search("比特币今日行情",[rows])
        for bad in ("价格是999美元[1]", "报价为100美元[2]", "无来源[9]", "https://fake.example",
                    "收益10%", "好的，云云来帮你联网搜索", "请稍等"):
            self.assertTrue(search.invalid_answer(bad,res),bad)
        self.assertFalse(search.invalid_answer("报价100美元[1]",res))


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_retry_and_save(self):
        for retry in ("根据报道[1]，比特币市场有变化。", "还是错误[42]"):
            request = AsyncMock()
            request.json.return_value = dict(question="今天比特币行情",conv_id="a",history=[])
            rows = pages("比特币")
            with patch.object(server,"db") as db, patch.object(server.core,"web_search",return_value=rows) as web, \
                 patch.object(server.replies,"chat_chunks",side_effect=[["错误报价1000美元[1]"],[retry]]) as chat:
                db.get_conversation.return_value = {}
                response = await server.api_chat_stream(request)
                events = [json.loads(line[6:]) async for line in response.body_iterator]
                final = events[-1]
                self.assertEqual(final["type"],"done",final)
                self.assertEqual(final["tool"]["attempts"],1)
                self.assertEqual(final["model"],None if "[42]" in retry else server.core.MODEL)
                self.assertNotIn("1000美元",str(events))
                self.assertNotIn("[42]",str(events))
                self.assertIn(rows[0]["url"],final["answer"])
                self.assertEqual(db.save_turn.call_args.args[2],final["answer"])
                self.assertEqual(chat.call_count,2)
                web.assert_called_once()
                db.save_turn.assert_called_once()

    async def test_generation_failure(self):
        request = AsyncMock()
        request.json.return_value = dict(question="今天比特币行情",history=[])
        with patch.object(server.core,"web_search",return_value=pages("比特币","我认为")) as web, \
             patch.object(server.replies,"chat_chunks",side_effect=TimeoutError()):
            response = await server.api_chat_stream(request)
            events = [json.loads(line[6:]) async for line in response.body_iterator]
            final = events[-1]
            self.assertEqual(final["type"],"done")
            self.assertIn("摘要摘录",final["answer"])
            self.assertIn("我认为",final["answer"])
            self.assertTrue(final["tool"]["excerpts"])
            self.assertIsNone(final["model"])
            web.assert_called_once()
