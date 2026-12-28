"""Bounded public headline providers. Never send account or wallet data."""
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
from time import monotonic
from urllib.parse import urlsplit
from xml.etree import ElementTree

import requests

FEEDS = {
    "coindesk": ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    "fed": ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    "ecb": ("European Central Bank", "https://www.ecb.europa.eu/rss/press.html"),
}
PROVIDERS = {"newsdata": "NewsData.io", **{key: value[0] for key, value in FEEDS.items()}}
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Headline:
    title: str
    source: str
    published: datetime | None
    url: str
    provider: str


@dataclass(frozen=True)
class ProviderResult:
    provider: str
    state: str
    articles: tuple[Headline, ...] = ()


class FeedError(Exception):
    pass


def safe_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    try:
        parsed = urlsplit(value)
        return value if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else ""
    except ValueError:
        return ""


def clean(value, max_length=300):
    return " ".join(value.split())[:max_length] if isinstance(value, str) else ""


def published(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            result = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if result.tzinfo is None:
        # NewsData documents UTC publication timestamps.
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def parse_rss(raw, provider):
    # Reject DTD/entity declarations before parsing untrusted XML.
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper() or b"\x00" in raw:
        raise FeedError("Invalid XML")
    root = ElementTree.fromstring(raw)
    if root.tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise FeedError("Invalid RSS channel")
        rows = channel.findall("item")
    elif root.tag == "{http://www.w3.org/2005/Atom}feed":
        rows = root.findall("{http://www.w3.org/2005/Atom}entry")
    else:
        raise FeedError("Unexpected feed format")
    articles = []
    for row in rows[:50]:
        title = clean(row.findtext("title") or row.findtext("{*}title"))
        url = safe_url(row.findtext("link"))
        if not url:
            for link in row.findall("{*}link"):
                if link.get("rel", "alternate") == "alternate":
                    url = safe_url(link.get("href"))
                    if url:
                        break
        stamp = published(row.findtext("pubDate") or row.findtext("{*}published") or row.findtext("{*}updated"))
        if title and url:
            articles.append(Headline(title, PROVIDERS[provider], stamp, url, provider))
    if rows and not articles:
        raise FeedError("No valid headline records")
    return tuple(articles)


def parse_newsdata(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("status") != "success" or not isinstance(data.get("results"), list):
        raise FeedError("Unexpected NewsData response")
    articles = []
    for row in data["results"][:50]:
        if not isinstance(row, dict):
            continue
        title = clean(row.get("title"))
        url = safe_url(row.get("url") or row.get("link"))
        source = clean(row.get("source_name") or row.get("source_id") or row.get("publisher")) or "NewsData.io"
        stamp = published(row.get("published_at") or row.get("pubDate"))
        if title and url:
            articles.append(Headline(title, source, stamp, url, "newsdata"))
    if data["results"] and not articles:
        raise FeedError("No valid headline records")
    return tuple(articles)


def fetch_bytes(url, *, getter, headers=None, params=None):
    deadline = monotonic() + 15
    with getter(url, headers=headers or {}, params=params, timeout=(4, 5),
                allow_redirects=False, stream=True) as response:
        if response.status_code == 429:
            raise FeedError("Rate limited")
        if response.status_code in (401, 403):
            raise FeedError("Access denied")
        if response.status_code != 200:
            raise FeedError("Unavailable")
        data = bytearray()
        for part in response.iter_content(16384):
            if monotonic() > deadline or len(data)+len(part) > MAX_BYTES:
                raise FeedError("Response limit exceeded")
            data.extend(part)
    return bytes(data)


def fetch_news(*, environ=None, getter=None):
    environ = os.environ if environ is None else environ
    getter = requests.get if getter is None else getter
    enabled = {part.strip().lower() for part in environ.get(
        "STELLARBOT_NEWS_PROVIDERS", ",".join(PROVIDERS)).split(",")}
    results = []
    for provider in PROVIDERS:
        if provider not in enabled:
            results.append(ProviderResult(provider, "Disabled"))
            continue
        key = environ.get("STELLARBOT_NEWSDATA_API_KEY", "").strip()
        if provider == "newsdata" and not key:
            results.append(ProviderResult(provider, "API key required"))
            continue
        try:
            if provider == "newsdata":
                query = environ.get("STELLARBOT_NEWSDATA_QUERY", "Stellar OR XLM OR Soroban")[:200]
                raw = fetch_bytes("https://newsdata.io/api/2/news", getter=getter,
                    headers={"X-ACCESS-KEY": key}, params={"q": query, "language": "en"})
                articles = parse_newsdata(raw)
            else:
                raw = fetch_bytes(FEEDS[provider][1], getter=getter)
                articles = parse_rss(raw, provider)
            results.append(ProviderResult(provider, "Ready" if articles else "No headlines", articles))
        except FeedError as exc:
            results.append(ProviderResult(provider, str(exc)))
        except (requests.RequestException, ValueError, TypeError, ElementTree.ParseError, OverflowError):
            # Never forward exception text (it can include credentials or provider data).
            results.append(ProviderResult(provider, "Unavailable"))
    return tuple(results)


def ordered_headlines(articles):
    seen = set()
    result = []
    for article in sorted(articles, key=lambda a: a.published or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        if article.url in seen or article.title.casefold() in seen:
            continue
        seen.update((article.url, article.title.casefold()))
        result.append(article)
    return result[:100]
