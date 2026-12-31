"""仅访问公开网页，连接已检查的地址，保留原域名做 HTTPS 证书校验。"""
import http.client
import ipaddress
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin, quote

LIMIT = 512 * 1024


def _address(host, port):
    if host.lower().rstrip(".").endswith((".local", ".localhost", ".example", ".invalid", ".test")):
        raise ValueError("非公网域名")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for *_, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise ValueError("非公网地址")
        if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo):
            raise ValueError("非公网地址")
    return addresses[0][-1][0]


def fetch(url, *, rss=False):
    deadline = time.monotonic() + 4
    for _ in range(3):
        if re.search(r"[\s\\\x00-\x1f]", url) or len(url) > 3000:
            raise ValueError("链接无效")
        p = urlsplit(url)
        port = {"http": 80, "https": 443}.get(p.scheme)
        if not port or not p.hostname or p.username is not None or p.port not in (None, port):
            raise ValueError("地址或端口不支持")
        host = p.hostname.encode("idna").decode()
        ip = _address(host, port)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        cls = http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection
        conn = cls(host, port, timeout=remaining)
        # 不再按域名解析第二次，防止重定向或 DNS 切换至内网。
        conn._create_connection = lambda addr, timeout, *args: socket.create_connection((ip, port), timeout)
        try:
            path = quote((p.path or "/") + ("?" + p.query if p.query else ""), safe="/?%&=;:+,@!$'()*~-")
            conn.request("GET", path, headers={"User-Agent": "Xingyunji/1.0", "Accept-Encoding": "identity"})
            with conn.getresponse() as res:
                if res.status in (301, 302, 303, 307, 308) and res.getheader("Location"):
                    url = urljoin(url, res.getheader("Location"))
                    continue
                allowed = ("application/rss+xml", "application/xml", "text/xml") if rss else ("text/html", "application/xhtml+xml")
                if res.status != 200 or res.headers.get_content_type() not in allowed:
                    return ""
                buf = bytearray()
                while len(buf) < LIMIT:
                    if time.monotonic() > deadline:
                        raise TimeoutError()
                    chunk = res.read1(min(32768, LIMIT - len(buf)))
                    if not chunk:
                        break
                    buf.extend(chunk)
                charset = res.headers.get_content_charset() or "utf-8"
                if charset.lower() in ("gb2312", "gbk"):
                    charset = "gb18030"
                return buf.decode(charset, errors="replace")
        finally:
            conn.close()
    return ""


class Paragraphs(HTMLParser):
    """没有 BeautifulSoup 时，仍能提取普通 HTML 的正文段落。"""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.date = ""
        self.skip = 0
        self.current = None

    ignored = {"script", "style", "footer", "nav", "aside", "form", "noscript", "template", "svg"}

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.skip += 1
        elif not self.skip:
            if tag == "p":
                self.current = []
            elif tag == "meta":
                a = dict(attrs)
                if (a.get("property") or a.get("name") or "").lower() in ("article:published_time", "datepublished", "pubdate"):
                    self.date = (a.get("content") or "")[:10]

    def handle_data(self, data):
        if not self.skip and self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag in self.ignored:
            self.skip = max(0, self.skip - 1)
        if tag == "p" and self.current is not None:
            self.rows.append("".join(self.current))
            self.current = None


def extract(html):
    parsed = Paragraphs()
    parsed.feed(html)
    rows = parsed.rows
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        pass
    else:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup.select("nav, aside, footer, form, script, style, noscript, template, svg, [hidden]"):
            tag.decompose()
        main = soup.find("article") or soup.find("main") or soup
        rows = [p.get_text(" ", strip=True) for p in main.find_all("p")]
    clean = dict.fromkeys(" ".join(row.split()) for row in rows)
    text = "\n".join(row for row in clean if len(row) >= 20)[:4500]
    return (text, parsed.date) if len(text) >= 60 else ("", "")


def read(url):
    try:
        return extract(fetch(url))
    except Exception:
        # 单个站点拒绝访问、超时或编码异常时，仍可保留原始检索摘要。
        return "", ""
