"""隔离用户模型配置和 Ollama 的管理接口测试。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch, MagicMock

import fastapi_server as api
import model_manager as m
from starlette.requests import Request


class Management(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(m, "FILE", Path(tmp)/"models.json"))
        self.cfg = dict(fast="small", deep="large", context=4096, keep="0s")
        self.models = [dict(name="small", size=2*m.GIB), dict(name="large", size=7*m.GIB)]

    def test_recommend(self):
        low = m.recommend(dict(cards=[{"total":4096}], ram=24), self.models)
        self.assertEqual(low["fast"], "small")
        self.assertTrue(low["mixed"])
        high = m.recommend(dict(cards=[{"total":16384}], ram=32), self.models)
        self.assertEqual(high["context"], 8192)
        self.assertFalse(high["mixed"])
        self.assertIsNone(m.recommend({}, []))

    def test_invalid(self):
        for cfg in [None, {}, dict(self.cfg, keep=-1), dict(self.cfg, context=1),
                    dict(self.cfg, context=False), dict(self.cfg, extra=True)]:
            with self.assertRaises(ValueError):
                m.validate(cfg)

    def test_catalog(self):
        rows = self.models + [{"name":"test:cloud"}, {"name":"nomic-embed-text:latest"},
                               {"name":"bge-m3"}, {"name":"hidden", "remote_host":"other"}]
        with patch.object(m,"query",return_value={"models":rows}):
            self.assertEqual([r["name"] for r in m.catalog("")], ["small","large"])

    def test_save_and_rollback(self):
        with patch.object(m, "catalog", return_value=self.models), patch.object(m, "query") as info:
            info.return_value = {"capabilities":["completion"]}
            m.save("", self.cfg)
            for problem in [{"capabilities":["embedding"]}, {"model_info":{"a.context_length":2048}}]:
                info.return_value = problem
                with self.assertRaises(ValueError):
                    m.save("", dict(self.cfg, context=8192))
            with self.assertRaises(ValueError):
                m.save("", dict(self.cfg, fast="missing"))
            self.assertEqual(m.config(api.core), self.cfg)

    def test_broken_config(self):
        m.FILE.write_text("{",encoding="utf8")
        self.assertEqual(m.config(api.core)["fast"], api.core.FAST_MODEL)

    def test_local_admin(self):
        def request(ip, origin):
            return Request(dict(type="http", scheme="http", client=(ip,1234), path="/api/models",
                                headers=[(b"host",b"localhost:8888"),(b"origin",origin)],query_string=b""))
        api._local_admin(request("127.0.0.1",b"http://localhost:8888"))
        for ip, origin in [("192.168.1.1",b"http://localhost:8888"),("127.0.0.1",b"https://example.org")]:
            with self.assertRaises(api.HTTPException):
                api._local_admin(request(ip,origin))

    def test_stats(self):
        response = MagicMock()
        response.__enter__.return_value = [b'{"done":true,"eval_count":8,"eval_duration":500000000}']
        stats = {}
        with patch.object(api.replies.urllib.request,"urlopen",return_value=response) as send:
            list(api.replies.chat_chunks("http://localhost/chat", [], "small", "0s", context=4096, stats=stats))
            payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["options"]["num_ctx"],4096)
        self.assertEqual(payload["keep_alive"],"0s")
        self.assertEqual(stats["speed"],16)

    async def test_routing(self):
        m.FILE.write_text(json.dumps(self.cfg))
        req = AsyncMock()
        req.json.return_value = dict(question="你好", mode="auto", history=[])
        with patch.object(api, "db", None), patch.object(api.replies,"chat_chunks",
                side_effect=[["[[NEED_R1]]"], ["复核完成"]]) as chat:
            response = await api.api_chat_stream(req)
            events = [json.loads(f[6:]) async for f in response.body_iterator]
            self.assertEqual([c.args[2] for c in chat.call_args_list], ["small", "large"])
            self.assertEqual(events[-1]["model"], "large")
            self.assertEqual(chat.call_args.kwargs["context"], 4096)
