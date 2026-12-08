"""Wikimedia Commons: image URL, author and licence for each file (verifiable attribution)."""
import httpx

from ..textutil import short, strip_html
from .http import request

API = "https://commons.wikimedia.org/w/api.php"
EXT_FIELDS = "Artist|LicenseShortName|LicenseUrl|ImageDescription|ObjectName|Credit|UsageTerms|AttributionRequired"


def norm_file(name: str) -> str:
    name = name.split(":", 1)[-1] if name.lower().startswith(("file:", "файл:")) else name
    name = name.replace("_", " ").strip()
    return name[:1].upper() + name[1:]


async def image_infos(client: httpx.AsyncClient, names: list[str], width: int = 640) -> dict[str, dict]:
    """Returns {normalized file name: info}. Files missing on Commons are skipped (not free)."""
    names = list(dict.fromkeys(norm_file(n) for n in names if n))
    out: dict[str, dict] = {}
    for i in range(0, len(names), 40):
        batch = names[i : i + 40]
        params = {
            "action": "query", "format": "json", "formatversion": "2",
            "titles": "|".join("File:" + n for n in batch), "prop": "imageinfo",
            "iiprop": "url|extmetadata|mime|size", "iiurlwidth": str(width), "iiextmetadatafilter": EXT_FIELDS,
        }
        d = await request(client, "GET", API, params=params, service="Wikimedia Commons")
        for p in d.get("query", {}).get("pages", []) or []:
            if p.get("missing") or not p.get("imageinfo"):
                continue
            ii = p["imageinfo"][0]
            if ii.get("mime") not in ("image/jpeg", "image/png", "image/webp", "image/svg+xml", "image/gif"):
                continue
            em = {k: (v or {}).get("value", "") for k, v in (ii.get("extmetadata") or {}).items()}
            name = norm_file(p["title"])
            out[name] = {
                "file": name,
                "file_page": ii.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/File:{name.replace(' ', '_')}",
                "image_url": ii.get("url"),
                "thumb_url": ii.get("thumburl") or ii.get("url"),
                "width": ii.get("width"),
                "height": ii.get("height"),
                "mime": ii.get("mime"),
                "author": short(strip_html(em.get("Artist")) or "неизвестен", 120),
                "license": strip_html(em.get("LicenseShortName")) or strip_html(em.get("UsageTerms")) or "см. страницу файла",
                "license_url": strip_html(em.get("LicenseUrl")) or None,
                "credit": short(strip_html(em.get("Credit")), 160),
                "description": short(strip_html(em.get("ImageDescription")), 220),
                "attribution_required": em.get("AttributionRequired") == "true",
            }
    return out
