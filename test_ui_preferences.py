"""记忆面板接口测试，不访问真实用户数据。"""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import fastapi_server as api


class PanelTests(unittest.TestCase):
    def setUp(self):
        mock = patch.object(api, "_db")
        self.db = mock.start().return_value
        self.addCleanup(mock.stop)

    def test_read_only_profile(self):
        self.db.read_personality.return_value = ({"name": "主人"}, [{"user": "私有反馈"}])
        self.assertEqual(api.preferences_get(), {"name": "主人"})

    def test_save_and_clear(self):
        api.preferences_save({"name": "主人", "each": True, "ending": "喵"})
        self.db.change_defaults.assert_called_with(dict(name="主人", tone=None, each=True, ending="喵"))
        api.preferences_save({"ending": "", "each": True})
        self.db.change_defaults.assert_called_with(dict(name=None, tone=None, each=None, ending=None))

    def test_invalid_settings(self):
        for body in ({"each": "false"}, {"tone": []}, {"ending": "a\nb"}, {"name": "x"*13}):
            with self.assertRaises(api.HTTPException) as error:
                api.preferences_save(body)
            self.assertEqual(error.exception.status_code, 422)
        self.db.change_defaults.assert_not_called()

    def update(self, version):
        request = AsyncMock()
        request.json.return_value = {"summary": "旧内容", "expected_updated_at": version}
        return asyncio.run(api.api_conversation_update("abc", request))

    def test_conflict(self):
        self.db.update_conversation.return_value = False
        with self.assertRaises(api.HTTPException) as error:
            self.update(123)
        self.assertEqual(error.exception.status_code, 409)
        self.db.update_conversation.assert_called_once_with("abc", summary="旧内容", expected_updated_at=123)

    def test_bad_version(self):
        with self.assertRaises(api.HTTPException) as error:
            self.update(None)
        self.assertEqual(error.exception.status_code, 422)
        self.db.update_conversation.assert_not_called()
