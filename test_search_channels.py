"""离线验证搜索降级、网页阅读与原聊天引用的衔接。"""
from datetime import date, timedelta
import os
import unittest
from unittest.mock import patch, Mock
import page_reader
import search_agent
import search_channels as channels
from search_fixtures import pages


class Channels(unittest.TestCase):
    def test_free_first(self):
        paid = Mock()
        with patch.object(channels, "ddgs_search", return_value=pages()), \
             patch.object(channels, "rss_search") as rss:
            self.assertEqual(channels.search("测试", 5, paid)[0]["provider"], "DDGS")
            paid.assert_not_called()
            rss.assert_not_called()

    def test_rss(self):
        xml = "<rss><channel><item><title>资料</title><link>https://one.example/a</link>" \
              "<description>Python programming language tutorial</description></item></channel></rss>"
        with patch.object(channels, "ddgs_search", side_effect=TimeoutError()), \
             patch.object(page_reader, "fetch", return_value=xml):
            rows = channels.search("Python", 2, Mock())
            self.assertEqual(rows[0]["provider"], "Bing RSS")
            self.assertEqual(rows[0]["url"], "https://one.example/a")

    def test_optional_bocha(self):
        paid = Mock(return_value=pages())
        with patch.object(channels, "ddgs_search", return_value=[{"name": "坏链接"}]), \
             patch.object(channels, "rss_search", side_effect=TimeoutError()), \
             patch.dict(os.environ, XINGYUN_BOCHA="1"):
            self.assertEqual(channels.search("测试", 5, paid)[0]["provider"], "博查")
            os.environ["XINGYUN_BOCHA"] = "0"
            self.assertEqual(channels.search("测试", 5, paid), [])
            paid.assert_called_once()

    def test_page(self):
        html = '<meta property="article:published_time" content="2026-04-15T10:00:00">' \
               '<nav><p>bad menu bad menu bad menu</p></nav><article><p>' + "有效内容"*20 + \
               '</p><script>bad script</script></article>'
        text, stamp = page_reader.extract(html)
        self.assertEqual(stamp, "2026-04-15")
        self.assertEqual(text, "有效内容"*20)

    def test_private_or_redirect(self):
        with patch.object(page_reader.socket, "create_connection") as conn:
            for url in ("file:///C:/temp", "http://127.0.0.1", "https://[::1]", "http://10.0.0.1",
                        "http://169.254.169.254", "https://host:9000", "https://user@host/"):
                self.assertEqual(page_reader.read(url), ("", ""))
            conn.assert_not_called()
        with patch.object(page_reader.http.client, "HTTPSConnection") as https, \
             patch.object(page_reader.socket, "getaddrinfo", side_effect=[
                 [(None, ("8.8.8.8", 443))], [(None, ("192.168.1.1", 443))]]):
            resp = https.return_value.getresponse.return_value.__enter__.return_value
            resp.status = 302
            resp.getheader.return_value = "https://intranet/"
            self.assertEqual(page_reader.read("https://public.org/"), ("", ""))
            https.assert_called_once()

    def result(self, article, stamp):
        rows = [dict(r, provider="DDGS", datePublished="") for r in pages("比特币")]
        with patch.object(search_agent.core, "web_search", return_value=rows), \
             patch.object(page_reader, "read", return_value=(article, stamp)) as read:
            gen = search_agent.run("今天比特币行情")
            with self.assertRaises(StopIteration) as result:
                while True:
                    next(gen)
            self.assertLessEqual(read.call_count, 2)
            return result.exception.value

    def test_article_quotes(self):
        result = self.result("比特币报价100美元。", date.today().isoformat())
        self.assertIn("正文摘录", result.prompt)
        self.assertFalse(search_agent.invalid_answer("100美元[1]", result))
        self.assertIn("DDGS · 正文摘录", search_agent.attach("回答", result))
        self.assertFalse(result.warning)

    def test_stale_page_rejected(self):
        result = self.result("比特币旧报道", (date.today()-timedelta(days=40)).isoformat())
        self.assertFalse(result.ok)

    def test_snippet_fallback(self):
        result = self.result("", "")
        self.assertTrue(result.ok)
        self.assertIn("无法确认时效", result.warning)
        self.assertIn("DDGS · 搜索摘要", search_agent.attach("回答", result))

    def test_last_supplement(self):
        paid = Mock(return_value=pages())
        with patch.dict(os.environ, XINGYUN_BOCHA="1"), patch.object(channels, "ddgs_search") as free:
            self.assertEqual(channels.search("测试", 5, paid, supplement=2)[0]["provider"], "博查")
            free.assert_not_called()

    def test_full_free_flow(self):
        rows = pages("比特币")
        html = "<article><p>" + "比特币行情报告，正文内容。" * 8 + "</p></article>"
        with patch.object(channels, "ddgs_search", return_value=rows), \
             patch.object(page_reader, "fetch", return_value=html), \
             patch.object(search_agent.core, "_bocha") as paid:
            stream = search_agent.run("比特币行情")
            with self.assertRaises(StopIteration) as done:
                while True:
                    next(stream)
            result = done.exception.value
            paid.assert_not_called()
            self.assertIn("正文内容", result.prompt)
            self.assertEqual(len(result.sources), 2)
            self.assertEqual(result.attempts, 1)
