"""不连接用户数据库或模型的页面、启动入口和旧会话迁移测试。"""
import runpy
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import db
import fastapi_server as server
import rag


class HomepageTests(unittest.TestCase):
    def test_daily_assistant_only(self):
        routes = {r.path: r.endpoint for r in server.app.routes}
        for path in ("/", "/assistant", "/index.html", "/chat.html"):
            self.assertIs(routes[path], server.chat_page)
        self.assertNotIn("/api/rag/stream", routes)
        self.assertNotIn("/api/knowledge/stats", routes)
        self.assertNotIn("课程首页", Path(server.CHAT_FILE).read_text(encoding="utf8"))


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.enterContext(patch.object(db, "get_conn", return_value=self.conn))

    def migrate(self):
        return db.import_legacy("task", "标题", 100, 101, None, None,
                                [{"user": "提问", "ai": "回答"}])

    def test_resume(self):
        self.cur.fetchall.return_value = [{"role": "user", "content": "提问"}]
        self.assertEqual(self.migrate(), 1)
        self.assertEqual(self.cur.executemany.call_args.args[1],
                         [("task", "assistant", "回答", 101)])
        self.conn.commit.assert_called_once()

    def test_repeat(self):
        self.cur.fetchall.return_value = [{"role": "user", "content": "提问"},
                                          {"role": "assistant", "content": "回答"}]
        self.assertEqual(self.migrate(), 0)
        self.cur.executemany.assert_not_called()

    def test_conflict(self):
        self.cur.fetchall.return_value = [{"role": "user", "content": "其他内容"}]
        with self.assertRaises(ValueError):
            self.migrate()
        self.conn.rollback.assert_called_once()
        self.cur.executemany.assert_not_called()

    def test_failure(self):
        self.cur.fetchall.return_value = []
        self.cur.executemany.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.migrate()
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()


class IntegrationTests(unittest.TestCase):
    def test_legacy_entry(self):
        with patch.object(server, "main") as main, self.assertRaises(SystemExit):
            runpy.run_path(server.core.__file__, run_name="__main__")
        main.assert_called_once()

    def test_assets(self):
        root = Path(__file__).resolve().parent
        self.assertEqual(Path(rag.KNOWLEDGE_DIR), root / "knowledge")
        self.assertEqual(Path(rag.INDEX_FILE), root / "knowledge_index.json")
        page = Path(server.chat_page().path).read_text("utf8")
        self.assertIn('src="chat.app.js"', page)
        self.assertEqual(Path(server.chat_script().path), root / "chat.app.js")
        self.assertIn("/chat.app.js", {route.path for route in server.app.routes})
