import json
from datetime import datetime, timezone

import pytest
import requests

from stellarbot_app.news import (
    FEEDS, FeedError, fetch_news, ordered_headlines, parse_newsdata, parse_rss,
)

RSS = b"""<rss version="2.0"><channel><item>
<title>Stellar ecosystem update</title><link>https://example.org/story</link>
<pubDate>Mon, 28 Dec 2026 08:00:00 GMT</pubDate>
</item></channel></rss>"""


class Response:
    def __init__(self, content, status=200):
        self.content = content
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, _size):
        yield self.content


def test_public_feeds_work_without_a_key_and_partial_failure_is_visible():
    calls = []
    def getter(url, **kw):
        calls.append((url, kw))
        if url == FEEDS["fed"][1]:
            raise requests.Timeout()
        if url == FEEDS["ecb"][1]:
            return Response(b"", 429)
        return Response(RSS)
    results = {r.provider: r for r in fetch_news(environ={}, getter=getter)}
    assert results["newsdata"].state == "API key required"
    assert results["coindesk"].state == "Ready"
    assert results["fed"].state == "Unavailable"
    assert results["ecb"].state == "Rate limited"
    assert len(calls) == 3
    assert all(kw["allow_redirects"] is False and kw["stream"] is True for _, kw in calls)
    assert results["coindesk"].articles[0].published == datetime(2026, 12, 28, 8, tzinfo=timezone.utc)


def test_newsdata_key_in_header_only_and_configurable_provider_selection():
    def getter(url, **kw):
        assert url == "https://newsdata.io/api/2/news"
        assert kw["headers"] == {"X-ACCESS-KEY": "fixture-secret"}
        assert kw["params"] == {"q": "XLM", "language": "en"}
        return Response(json.dumps({"status":"success","results":[
            {"title":"XLM update","url":"https://example.org/xlm","published_at":"2026-12-28T09:00:00Z","source_id":"source"}
        ]}).encode())
    results = fetch_news(environ={
        "STELLARBOT_NEWS_PROVIDERS":"newsdata",
        "STELLARBOT_NEWSDATA_API_KEY":"fixture-secret",
        "STELLARBOT_NEWSDATA_QUERY":"XLM",
    }, getter=getter)
    assert results[0].state == "Ready"
    assert all(r.state == "Disabled" for r in results[1:])
    assert results[0].articles[0].source == "source"


def test_safe_parsing_and_deduplication():
    a = parse_rss(RSS, "coindesk")[0]
    b = parse_newsdata(json.dumps({"status":"success","results":[
        {"title":a.title,"link":a.url,"pubDate":"2026-12-28 09:00:00"}
    ]}).encode())[0]
    assert ordered_headlines([a,b]) == [b]
    with pytest.raises(FeedError):
        parse_rss(b'<!DOCTYPE rss [<!ENTITY x "evil">]><rss/>', "fed")
    with pytest.raises(FeedError):
        parse_newsdata(b'{"status":"success","results":[{"title":"Bad","url":"file:///tmp/a"}]}')
    assert parse_rss(b"<rss><channel/></rss>", "fed") == ()


def test_news_frame_real_headline_and_cached_failure(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from src.modules.frames.forex_news import ForexNews
    from stellarbot_app.news import ProviderResult

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    controller = SimpleNamespace(offline=True)
    frame = ForexNews(controller=controller)
    assert "Offline" in frame.status_label.text()
    controller.offline = False
    articles = parse_rss(RSS, "coindesk")
    frame._on_news_fetched((ProviderResult("coindesk", "Ready", articles),), "")
    assert frame.table.rowCount() == 1
    assert frame.table.item(0, 2).text() == articles[0].title
    frame._on_news_fetched((ProviderResult("coindesk", "Unavailable"),), "")
    assert frame.table.item(0, 3).text() == "Cached"
    frame.search.setText("no matching headline")
    assert frame.table.rowCount() == 0
    frame.close()
    app.processEvents()
