"""把免费检索与原有博查接口统一成相同的网页记录。"""
from html import unescape
import os
import re
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree
import page_reader


def ddgs_search(query, limit):
    from ddgs import DDGS
    period = "d" if re.search("今天|今日|实时|刚刚|现价", query) else (
        "w" if re.search("最近|最新|新闻|近期", query) else None)
    result = DDGS(timeout=5).text(query, region="cn-zh", timelimit=period,
                                  max_results=limit, backend="duckduckgo,bing")
    return [dict(name=r.get("title"), url=r.get("href") or r.get("url"),
                 snippet=r.get("body"), datePublished=r.get("date")) for r in result]


def rss_search(query, limit):
    url = "https://www.bing.com/search?" + urlencode(dict(q=query, format="rss", count=limit))
    xml = page_reader.fetch(url, rss=True)
    if not xml or "<!DOCTYPE" in xml.upper():
        return []
    rows = []
    for item in ElementTree.fromstring(xml).findall("./channel/item")[:limit]:
        desc = unescape(re.sub("<[^>]+>", " ", item.findtext("description") or ""))
        # 搜索源的 pubDate 可能只是收录时间，不能充当文章发布时间。
        rows.append(dict(name=item.findtext("title"), url=item.findtext("link"), snippet=desc))
    return rows


def valid(row):
    if not isinstance(row, dict) or not str(row.get("name") or "").strip():
        return False
    if len(" ".join(str(row.get("summary") or row.get("snippet") or "").split())) < 16:
        return False
    try:
        url = str(row.get("url") or "")
        p = urlsplit(url)
        return (p.scheme in ("http", "https") and p.hostname and p.username is None
                and p.port != 0 and len(url) <= 1800 and not re.search(r'[\s<>"\\\x00-\x1f]', url))
    except ValueError:
        return False


def search(query, limit, bocha, *, supplement=False):
    providers = [("DDGS", ddgs_search), ("Bing RSS", rss_search)]
    if supplement:
        providers.reverse()
    if os.environ.get("XINGYUN_BOCHA", "1") != "0":
        # 两轮免费结果仍不够时，最后一次补查优先用备用渠道。
        providers.insert(0 if supplement == 2 else len(providers), ("博查", bocha))
    errors = 0
    for name, provider in providers:
        try:
            rows = provider(query, limit)
            usable = [dict(row, provider=name) for row in rows if valid(row)]
            if usable:
                return usable[:limit]
        except Exception:
            # 搜索库的异常类型各不相同，不记录用户查询、密钥或第三方响应。
            errors += 1
    if errors == len(providers):
        raise RuntimeError("全部搜索渠道暂时不可用")
    return []


if __name__ == "__main__":
    # 独立连通性检查，不读取会话和 API 密钥，不消耗博查额度。
    success = False
    for channel, provider in (("DDGS", ddgs_search), ("Bing RSS", rss_search)):
        try:
            hits = [r for r in provider("Python programming language", 3) if valid(r)]
            print(f"{channel} 返回 {len(hits)} 条可用资料", flush=True)
            success |= bool(hits)
        except Exception as exc:
            print(f"{channel} 未连通（{type(exc).__name__}）", flush=True)
    try:
        body, _ = page_reader.extract(page_reader.fetch("https://docs.python.org/3/tutorial/index.html"))
        print(f"Python 官方教程正文提取 {len(body)} 字")
    except Exception as exc:
        print(f"公开网页读取失败（{type(exc).__name__}）")
    raise SystemExit(0 if success else 1)
