"""Wikimedia Pageviews REST API (free, no key): top articles + per-article daily views."""
import re
from datetime import date, timedelta
from urllib.parse import quote

import httpx

from .http import SourceError, request

BASE = "https://wikimedia.org/api/rest_v1/metrics/pageviews"

_NAMESPACES = {
    "служебная", "special", "википедия", "wikipedia", "файл", "file", "категория", "category",
    "шаблон", "template", "портал", "portal", "справка", "help", "обсуждение", "talk",
    "участник", "user", "модуль", "module", "mediawiki", "проект", "project", "draft", "инкубатор",
}
_MAIN_PAGES = {"заглавная_страница", "main_page", "-", "undefined", "служебная:поиск", "special:search"}
_LIST_PREFIXES = ("список_", "списки_", "list_of_", "lists_of_", "deaths_in_", "умершие_в_", "хронология_")
_BLOCK = ("порн", "porn", "xxx", "хентай", "hentai", "onlyfans", "xvideos", "xhamster", "секс", "_sex")


def is_candidate_title(title: str) -> tuple[bool, str]:
    """Filter out service pages and lists. Returns (ok, reason_if_rejected)."""
    t = title.lower()
    if t in _MAIN_PAGES:
        return False, "заглавная/служебная страница"
    if ":" in t and t.split(":", 1)[0] in _NAMESPACES:
        return False, "служебное пространство имён"
    if t.startswith(_LIST_PREFIXES):
        return False, "список, а не тема"
    if any(b in t for b in _BLOCK):
        return False, "фильтр 18+"
    if re.fullmatch(r"[\d_.\-]+", t):
        return False, "только цифры"
    return True, ""


def _enc(title: str) -> str:
    return quote(title.replace(" ", "_"), safe="")


async def top_articles(client: httpx.AsyncClient, lang: str, day: date) -> list[dict]:
    url = f"{BASE}/top/{lang}.wikipedia/all-access/{day:%Y/%m/%d}"
    data = await request(client, "GET", url, service="Wikimedia Pageviews", retries=1)
    items = data.get("items") or []
    if not items:
        raise SourceError("Wikimedia Pageviews", "пустой ответ")
    return [
        {"title": a["article"], "views": int(a["views"]), "rank": int(a["rank"])}
        for a in items[0].get("articles", [])
    ]


async def latest_top(client: httpx.AsyncClient, lang: str, today: date | None = None) -> tuple[date, list[dict]]:
    """Data for 'yesterday' appears with a delay; fall back to earlier days on 404."""
    today = today or date.today()
    last_err: Exception | None = None
    for back in (1, 2, 3):
        day = today - timedelta(days=back)
        try:
            return day, await top_articles(client, lang, day)
        except SourceError as e:
            last_err = e
            if e.status not in (404, None):
                raise
    raise last_err or SourceError("Wikimedia Pageviews", "нет данных за последние 3 дня")


async def daily_views(client: httpx.AsyncClient, lang: str, title: str, start: date, end: date,
                      retries: int = 3) -> list[int]:
    """Views per day in [start, end]; days without views are returned as 0."""
    url = (
        f"{BASE}/per-article/{lang}.wikipedia/all-access/user/{_enc(title)}/daily/"
        f"{start:%Y%m%d}00/{end:%Y%m%d}00"
    )
    data = await request(client, "GET", url, service="Wikimedia Pageviews", retries=retries)
    by_day = {str(i.get("timestamp", ""))[:8]: int(i.get("views", 0)) for i in data.get("items", [])}
    out, d = [], start
    while d <= end:
        out.append(by_day.get(f"{d:%Y%m%d}", 0))
        d += timedelta(days=1)
    return out


def pageviews_tool_url(lang: str, title: str) -> str:
    """Public, human-checkable chart of the same numbers."""
    return (
        "https://pageviews.wmcloud.org/?project="
        f"{lang}.wikipedia.org&platform=all-access&agent=user&range=latest-30&pages={_enc(title)}"
    )
