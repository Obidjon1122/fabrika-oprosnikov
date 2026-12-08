"""Wikipedia: REST summary, plain-text article split into sections, article images, similar articles."""
import re
from urllib.parse import quote

import httpx

from ..textutil import clean_text, strip_html
from .http import request

SKIP_SECTIONS = {
    "примечания", "литература", "ссылки", "см. также", "источники", "комментарии", "сноски",
    "notes", "references", "external links", "see also", "further reading", "sources",
    "bibliography", "citations", "footnotes", "галерея", "gallery",
}
_BAD_FILE = re.compile(
    r"(oojs|icon|wikipedia|wikimedia|commons-logo|wikidata|wikiquote|wikisource|wiktionary|wikinews|"
    r"disambig|ambox|question_book|edit-clear|padlock|red_pencil|symbol_|gear|"
    r"flag_of|coat_of_arms|герб|флаг|signature|подпись|autograph|map_|locator|blank)",
    re.I,
)


def api_url(lang: str) -> str:
    return f"https://{lang}.wikipedia.org/w/api.php"


def page_url(lang: str, title: str, oldid: int | str | None = None, anchor: str | None = None) -> str:
    t = quote(title.replace(" ", "_"), safe="()_,'")
    if oldid:
        url = f"https://{lang}.wikipedia.org/w/index.php?title={t}&oldid={oldid}"
    else:
        url = f"https://{lang}.wikipedia.org/wiki/{t}"
    if anchor:
        url += "#" + quote(anchor.replace(" ", "_"), safe="()_,'")
    return url


async def summary(client: httpx.AsyncClient, lang: str, title: str) -> dict:
    url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}"
    d = await request(client, "GET", url, service="Wikipedia REST", retries=1)
    return {
        "title": d.get("titles", {}).get("normalized") or d.get("title") or title,
        "type": d.get("type"),
        "description": d.get("description"),
        "extract": clean_text(d.get("extract")),
        "thumbnail": (d.get("thumbnail") or {}).get("source"),
        "wikibase_item": d.get("wikibase_item"),
        "revision": d.get("revision"),
        "page_url": (d.get("content_urls") or {}).get("desktop", {}).get("page") or page_url(lang, title),
    }


async def page_text(client: httpx.AsyncClient, lang: str, title: str) -> dict:
    params = {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
        "prop": "extracts|info|pageprops", "explaintext": "1", "exsectionformat": "wiki",
        "titles": title,
    }
    d = await request(client, "GET", api_url(lang), params=params, service="Wikipedia API")
    page = (d.get("query", {}).get("pages") or [{}])[0]
    if page.get("missing"):
        from .http import SourceError

        raise SourceError("Wikipedia API", f"статья «{title}» не найдена")
    pp = page.get("pageprops", {})
    return {
        "title": page.get("title", title),
        "extract": clean_text(page.get("extract", "")),
        "lastrevid": page.get("lastrevid"),
        "pageid": page.get("pageid"),
        "wikibase_item": pp.get("wikibase_item"),
        "page_image_free": pp.get("page_image_free"),
    }


def split_sections(extract: str, max_sections: int = 30) -> list[dict]:
    """Split a plain-text extract with '== Heading ==' markers into sections with paths."""
    parts = re.split(r"\n?(={2,6})\s*(.+?)\s*\1\n?", "\n" + extract)
    sections = []
    lead = parts[0].strip()
    if lead:
        sections.append({"title": "Вступление", "path": "Вступление", "anchor": None, "level": 1, "text": lead})
    stack: list[tuple[int, str]] = []
    skip_level: int | None = None
    i = 1
    while i + 2 <= len(parts):
        level = len(parts[i])
        heading = parts[i + 1].strip()
        body = parts[i + 2].strip() if i + 2 < len(parts) else ""
        i += 3
        if skip_level is not None and level > skip_level:
            continue
        skip_level = None
        if heading.lower() in SKIP_SECTIONS:
            skip_level = level
            continue
        stack = [s for s in stack if s[0] < level]
        stack.append((level, heading))
        path = " → ".join(h for _, h in stack)
        if len(body) >= 80:
            sections.append({"title": heading, "path": path, "anchor": heading, "level": level, "text": body})
        if len(sections) >= max_sections:
            break
    return sections


async def article_images(client: httpx.AsyncClient, lang: str, title: str, limit: int = 30) -> list[str]:
    """File names (Commons only — 'shared' repository = free licence) used in the article."""
    params = {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
        "titles": title, "generator": "images", "gimlimit": str(limit), "prop": "imageinfo",
        "iiprop": "mime|size",
    }
    d = await request(client, "GET", api_url(lang), params=params, service="Wikipedia API")
    names = []
    for p in d.get("query", {}).get("pages", []) or []:
        if p.get("imagerepository") != "shared":
            continue
        ii = (p.get("imageinfo") or [{}])[0]
        name = p["title"].split(":", 1)[-1]
        if ii.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if (ii.get("width") or 0) < 200 or _BAD_FILE.search(name.replace(" ", "_")):
            continue
        names.append(name)
    return names


async def similar(client: httpx.AsyncClient, lang: str, title: str, limit: int = 10) -> list[dict]:
    """'morelike:' CirrusSearch — articles similar to the topic (used for plausible distractors)."""
    params = {
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "search", "gsrsearch": f"morelike:{title}", "gsrlimit": str(limit), "gsrnamespace": "0",
        "prop": "pageimages|description|pageprops|extracts", "piprop": "name", "ppprop": "wikibase_item",
        "exintro": "1", "explaintext": "1", "exsentences": "2",
    }
    d = await request(client, "GET", api_url(lang), params=params, service="Wikipedia API (morelike)")
    out = []
    pages = sorted(d.get("query", {}).get("pages", []) or [], key=lambda p: p.get("index", 0))
    for p in pages:
        out.append({
            "title": p["title"],
            "description": p.get("description") or "",
            "extract": clean_text(p.get("extract", "")),
            "qid": (p.get("pageprops") or {}).get("wikibase_item"),
            "pageimage": p.get("pageimage"),
            "url": page_url(lang, p["title"]),
        })
    return out


def clean_meta(value: str | None) -> str:
    return strip_html(value)
