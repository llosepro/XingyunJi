"""v1.2.1 回归测试。只使用虚构的口令和临时配置。"""
import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from starlette.requests import Request

import db
import fastapi_server as api
import local_settings
import long_memory
import rag
from service_checks import AccessGuard
import task_planner


def request(client="127.0.0.1", host="localhost:8888", origin=None, password=None):
    headers = [(b"host", host.encode())]
    if origin:
        headers.append((b"origin", origin.encode()))
    if password:
        headers.append((b"authorization", b"Basic " + base64.b64encode(("xingyun:" + password).encode())))
    return Request(dict(type="http", path="/api/conversations", method="GET",
                        client=(client, 2000), headers=headers, scheme="http", query_string=b""))


class Access(unittest.TestCase):
    def test_local(self):
        guard = AccessGuard(None, "127.0.0.1")
        self.assertEqual(guard.check(request(origin="http://localhost:8888")), 200)
        self.assertEqual(guard.check(request(origin="https://example.org")), 403)
        self.assertEqual(guard.check(request(host="example.org")), 403)
        self.assertEqual(guard.check(request(client="192.168.1.2")), 403)

    def test_lan(self):
        pwd = "example-for-tests-only"
        with patch.dict(os.environ, {"PROXY_HOST":"0.0.0.0","XINGYUN_LAN_PASSWORD":""}):
            with self.assertRaises(RuntimeError):
                local_settings.bind_address()
            os.environ["XINGYUN_LAN_PASSWORD"] = pwd
            guard = AccessGuard(None, local_settings.bind_address())
            remote = dict(client="192.168.1.2", host="192.168.1.3:8888")
            self.assertEqual(guard.check(request(**remote)), 401)
            self.assertEqual(guard.check(request(**remote, password="wrong")), 401)
            self.assertEqual(guard.check(request(**remote, password=pwd)), 200)
            self.assertEqual(guard.check(request(**remote, password=pwd, origin="https://example.org")), 403)
            with self.assertRaises(api.HTTPException):
                api._local_admin(request(**remote, password=pwd))

    def test_keys(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True):
            file = Path(temp)/"test.json"
            with patch.object(local_settings, "PRIVATE_FILE", file):
                self.assertEqual(local_settings.secret("KEY"), "")
                file.write_text('{"KEY":"example"}',encoding="utf8")
                self.assertEqual(local_settings.secret("KEY"), "example")
                os.environ["KEY"] = "env"
                self.assertEqual(local_settings.secret("KEY"), "env")
                os.environ["KEY"] = ""
                self.assertEqual(local_settings.secret("KEY"), "")


class Health(unittest.TestCase):
    def test_down(self):
        with (
            patch.object(api.models, "query", side_effect=OSError("private")) as query,
            patch.object(api, "db") as store,
            patch.object(rag, "read_vectors", return_value={}),
        ):
            store.ping.side_effect = RuntimeError("private")
            self.assertTrue(api.api_health()["ok"])
            query.assert_not_called()
            r = api.api_health(True)
            self.assertFalse(r["ready"])
            self.assertFalse(any(r["checks"].values()))
            self.assertNotIn("private", json.dumps(r))

    def test_healthy(self):
        cfg = dict(fast="one", deep="two")
        tags = {"models":[{"name":v} for v in ("one","two",rag.EMBED_MODEL+":latest")]}
        with (
            patch.object(api.models, "config", return_value=cfg),
            patch.object(api.models, "query", return_value=tags),
            patch.object(api, "db") as store,
            patch.object(rag, "documents", return_value=[dict(file="a",text="b")]),
            patch.object(rag, "read_vectors", return_value={("a","b"):[1,2]}),
        ):
            store.ping.return_value = True
            self.assertTrue(api.api_health(True)["ready"])
            tags["models"].pop()
            self.assertFalse(api.api_health(True)["checks"]["embedding"])

    def test_reflection(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [{"content":"new"},{"content":"old"}]
        with patch.object(db,"get_conn",return_value=conn):
            self.assertEqual(db.recent_for_reflection("test")[0]["content"],"old")
        sql, params = cursor.execute.call_args.args
        self.assertEqual(params,("test",))
        self.assertIn("ORDER BY id DESC LIMIT 12",sql)
        self.assertNotIn("thinking",sql)
        conn.close.assert_called_once()


class Relevance(unittest.TestCase):
    def test_context(self):
        _, profile = long_memory.handle(long_memory.parse("记住经历：我们一起完成了C++递归练习"),{})
        for q in ("我们一起去吃饭吧", "我们之前一起去看电影吧", "我们已经完成了一个任务"):
            self.assertEqual(long_memory.recall(q,profile),"")
        self.assertIn("递归",long_memory.recall("上次我们一起做的C++练习",profile))

    def test_no_match(self):
        docs = list(rag.documents())
        vec = {(r["file"],r["text"]):[1,0] for r in docs}
        with patch.object(rag,"read_vectors",return_value=vec), patch.object(rag,"ollama_embed",return_value=[1,0]):
            for q in ("红烧茄子怎么做","月球的直径是多少","莫扎特出生在哪个城市","知识库里有没有烹饪教程"):
                self.assertEqual(rag.search(q),[],q)
            for q, expected in (("什么是栈","栈"),("给我讲讲递归","递归"),("TCP三次握手","三次握手")):
                self.assertIn(expected,rag.search(q)[0][1]["text"])

    def test_initial_number(self):
        for q,expected in (("先算10，再减去2","8"),("先算-1.5，再加2","0.5"),("先10，再乘3","30")):
            task = task_planner.parse(q)
            self.assertTrue(task_planner.calculate(task,1).answer.endswith(" = "+expected))
        self.assertFalse(task_planner.calculate(task_planner.parse("先算10再除以0"),1).ok)
