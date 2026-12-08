"""Google Trends 'Trending now' RSS (free, no key) — second popularity signal."""
import re
import xml.etree.ElementTree as ET

import httpx

from .http import request

URL = "https://trends.google.com/trending/rss"
NS = {"ht": "https://trends.google.com/trending/rss"}


def parse_rss(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        news = []
        for n in item.findall("ht:news_item", NS):
            news.append({
                "title": (n.findtext("ht:news_item_title", default="", namespaces=NS) or "").strip(),
                "url": (n.findtext("ht:news_item_url", default="", namespaces=NS) or "").strip(),
                "source": (n.findtext("ht:news_item_source", default="", namespaces=NS) or "").strip(),
            })
        out.append({
            "query": (item.findtext("title") or "").strip(),
            "traffic": (item.findtext("ht:approx_traffic", default="", namespaces=NS) or "").strip(),
            "pub_date": (item.findtext("pubDate") or "").strip(),
            "news": news[:3],
        })
    return out


async def fetch_trends(client: httpx.AsyncClient, geo: str) -> list[dict]:
    text = await request(client, "GET", URL, params={"geo": geo}, service="Google Trends RSS", as_json=False, retries=1)
    return parse_rss(text)


def _stems(s: str) -> list[str]:
    toks = re.findall(r"[a-zа-я0-9]+", s.lower().replace("ё", "е"))
    return [t[:5] for t in toks if len(t) >= 3]


def match_trend(title: str, trends: list[dict]) -> dict | None:
    """A trend matches a Wikipedia title if every significant word of the search query
    is present (by 5-letter stem) in the title. Single-word queries must match the
    title's first word (the main subject), to avoid weak matches."""
    t_stems = _stems(title)
    if not t_stems:
        return None
    t_set = set(t_stems)
    for tr in trends:
        q = _stems(tr["query"])
        if not q:
            continue
        if len(q) == 1 and q[0] != t_stems[0]:
            continue
        if all(s in t_set for s in q):
            return tr
    return None


def trends_url(geo: str) -> str:
    return f"https://trends.google.com/trending?geo={geo}"
