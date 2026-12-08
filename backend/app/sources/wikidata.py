"""Wikidata: structured facts (dates, people, places, numbers) + labels/images of related entities."""
import re
from urllib.parse import unquote

import httpx

from ..textutil import MONTHS_GEN, MONTHS_NOM
from .http import SourceError, request

API = "https://www.wikidata.org/w/api.php"
SPARQL = "https://query.wikidata.org/sparql"

# pid -> (Russian label, kind, category). category groups values that can serve as distractors for each other.
PROPS: dict[str, tuple[str, str, str]] = {
    "P569": ("Дата рождения", "time", "date"),
    "P570": ("Дата смерти", "time", "date"),
    "P571": ("Дата основания / создания", "time", "date"),
    "P577": ("Дата выхода", "time", "date"),
    "P580": ("Дата начала", "time", "date"),
    "P582": ("Дата окончания", "time", "date"),
    "P585": ("Дата события", "time", "date"),
    "P19": ("Место рождения", "item", "place"),
    "P20": ("Место смерти", "item", "place"),
    "P27": ("Гражданство", "item", "country"),
    "P495": ("Страна происхождения", "item", "country"),
    "P17": ("Страна", "item", "country"),
    "P131": ("Административная единица", "item", "place"),
    "P36": ("Столица", "item", "place"),
    "P106": ("Род деятельности", "item", "occupation"),
    "P39": ("Занимаемая должность", "item", "position"),
    "P102": ("Партия", "item", "org"),
    "P69": ("Образование", "item", "org"),
    "P108": ("Работодатель", "item", "org"),
    "P54": ("Спортивная команда", "item", "org"),
    "P641": ("Вид спорта", "item", "sport"),
    "P166": ("Награды", "item", "award"),
    "P26": ("Супруг(а)", "item", "person"),
    "P40": ("Дети", "item", "person"),
    "P22": ("Отец", "item", "person"),
    "P25": ("Мать", "item", "person"),
    "P57": ("Режиссёр", "item", "person"),
    "P58": ("Сценарист", "item", "person"),
    "P86": ("Композитор", "item", "person"),
    "P162": ("Продюсер", "item", "person"),
    "P161": ("В ролях", "item", "person"),
    "P50": ("Автор", "item", "person"),
    "P175": ("Исполнитель", "item", "person"),
    "P170": ("Создатель", "item", "person"),
    "P136": ("Жанр", "item", "genre"),
    "P449": ("Телеканал / платформа", "item", "org"),
    "P144": ("Основано на", "item", "work"),
    "P527": ("Состоит из", "item", "work"),
    "P179": ("Входит в серию", "item", "work"),
    "P1113": ("Число эпизодов", "quantity", "number"),
    "P2437": ("Число сезонов", "quantity", "number"),
    "P2047": ("Продолжительность, мин", "quantity", "number"),
    "P1082": ("Население", "quantity", "number"),
    "P1971": ("Число детей", "quantity", "number"),
}
MAX_VALUES = 12


def format_time(t: str, precision: int) -> tuple[str, int | None, str | None]:
    """'+1878-12-18T00:00:00Z' -> ('18 декабря 1878', 1878, '1878-12-18')."""
    m = re.match(r"([+-])(\d+)-(\d\d)-(\d\d)", t or "")
    if not m or m.group(1) == "-":
        return "", None, None
    y, mo, d = int(m.group(2)), int(m.group(3)), int(m.group(4))
    if precision >= 11 and mo and d:
        return f"{d} {MONTHS_GEN[mo - 1]} {y}", y, f"{y:04d}-{mo:02d}-{d:02d}"
    if precision == 10 and mo:
        return f"{MONTHS_NOM[mo - 1]} {y}", y, f"{y:04d}-{mo:02d}"
    if precision >= 9:
        return str(y), y, f"{y:04d}"
    return "", None, None


def _qual_year(claim: dict, pid: str) -> int | None:
    q = (claim.get("qualifiers") or {}).get(pid) or []
    if q and q[0].get("datavalue"):
        _, y, _ = format_time(q[0]["datavalue"]["value"].get("time"), q[0]["datavalue"]["value"].get("precision", 9))
        return y
    return None


async def entity(client: httpx.AsyncClient, qid: str, lang: str) -> dict:
    params = {
        "action": "wbgetentities", "format": "json", "ids": qid,
        "props": "claims|labels|descriptions", "languages": f"{lang}|en",
    }
    d = await request(client, "GET", API, params=params, service="Wikidata API")
    ent = (d.get("entities") or {}).get(qid)
    if not ent or "missing" in ent:
        raise SourceError("Wikidata API", f"сущность {qid} не найдена")
    return ent


def label_of(ent: dict, lang: str) -> str:
    labels = ent.get("labels") or {}
    return (labels.get(lang) or labels.get("en") or {}).get("value", "")


def extract_facts(ent: dict) -> tuple[list[dict], dict]:
    """Facts with raw values (entity values have only qid until labels are filled).
    Returns (facts, extra) where extra has image file and instance-of ids."""
    claims = ent.get("claims") or {}
    facts = []
    for pid, (label, kind, category) in PROPS.items():
        values = []
        for c in (claims.get(pid) or [])[: MAX_VALUES * 2]:
            if c.get("rank") == "deprecated":
                continue
            snak = c.get("mainsnak") or {}
            dv = snak.get("datavalue")
            if not dv:
                continue
            v = dv.get("value")
            if kind == "time":
                text, year, iso = format_time(v.get("time"), v.get("precision", 9))
                if year:
                    values.append({"text": text, "year": year, "iso": iso})
            elif kind == "item" and isinstance(v, dict) and v.get("id"):
                values.append({
                    "qid": v["id"], "text": None,
                    "start_year": _qual_year(c, "P580") or _qual_year(c, "P585"),
                    "end_year": _qual_year(c, "P582"),
                })
            elif kind == "quantity":
                try:
                    amount = float(v.get("amount", "0"))
                except (TypeError, ValueError):
                    continue
                if amount > 0:
                    values.append({"text": f"{int(amount):,}".replace(",", " ") if amount == int(amount) else str(amount), "amount": amount})
            if len(values) >= MAX_VALUES:
                break
        if values:
            facts.append({"pid": pid, "label": label, "kind": kind, "category": category, "values": values})
    p18 = [c["mainsnak"]["datavalue"]["value"] for c in claims.get("P18", []) if c.get("mainsnak", {}).get("datavalue")]
    p31 = [c["mainsnak"]["datavalue"]["value"]["id"] for c in claims.get("P31", []) if c.get("mainsnak", {}).get("datavalue")]
    return facts, {"image": p18[0] if p18 else None, "instance_of": p31, "is_human": "Q5" in p31}


async def describe(client: httpx.AsyncClient, qids: list[str], lang: str) -> dict[str, dict]:
    """Labels, descriptions, P18 image, 'is human' and a representative date for many entities (SPARQL).
    Falls back to wbgetentities labels if the query service is unavailable."""
    qids = [q for q in dict.fromkeys(qids) if re.fullmatch(r"Q\d+", q or "")][:80]
    if not qids:
        return {}
    query = (
        "SELECT ?item ?itemLabel ?itemDescription (SAMPLE(?img) AS ?image) (MIN(?d) AS ?date) (SAMPLE(?h) AS ?human) WHERE { "
        f"VALUES ?item {{ {' '.join('wd:' + q for q in qids)} }} "
        "OPTIONAL { ?item wdt:P18 ?img } "
        "OPTIONAL { ?item wdt:P577|wdt:P571|wdt:P569|wdt:P580 ?d } "
        "BIND(EXISTS { ?item wdt:P31 wd:Q5 } AS ?h) "
        f'SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{lang},en". }} '
        "} GROUP BY ?item ?itemLabel ?itemDescription"
    )
    try:
        d = await request(
            client, "GET", SPARQL, params={"query": query, "format": "json"},
            headers={"Accept": "application/sparql-results+json"}, service="Wikidata SPARQL", retries=1,
        )
        out = {}
        for b in d.get("results", {}).get("bindings", []):
            qid = b["item"]["value"].rsplit("/", 1)[-1]
            label = b.get("itemLabel", {}).get("value", "")
            if not label or re.fullmatch(r"Q\d+", label):
                continue
            img = b.get("image", {}).get("value")
            date_v = b.get("date", {}).get("value", "")
            ym = re.match(r"(-?)(\d{4})", date_v)
            out[qid] = {
                "label": label,
                "description": b.get("itemDescription", {}).get("value", ""),
                "image": unquote(img.rsplit("/Special:FilePath/", 1)[-1]) if img else None,
                "is_human": b.get("human", {}).get("value") == "true",
                "year": int(ym.group(2)) if ym and not ym.group(1) else None,
            }
        return out
    except SourceError:
        return await _labels_fallback(client, qids, lang)


async def _labels_fallback(client: httpx.AsyncClient, qids: list[str], lang: str) -> dict[str, dict]:
    out = {}
    for i in range(0, len(qids), 50):
        params = {
            "action": "wbgetentities", "format": "json", "ids": "|".join(qids[i : i + 50]),
            "props": "labels|descriptions", "languages": f"{lang}|en",
        }
        d = await request(client, "GET", API, params=params, service="Wikidata API")
        for qid, ent in (d.get("entities") or {}).items():
            label = label_of(ent, lang)
            if label:
                desc = (ent.get("descriptions") or {})
                out[qid] = {
                    "label": label, "description": (desc.get(lang) or desc.get("en") or {}).get("value", ""),
                    "image": None, "is_human": False, "year": None,
                }
    return out


def fill_labels(facts: list[dict], described: dict[str, dict]) -> list[dict]:
    """Attach labels to entity values; drop values that have no label in the target language."""
    out = []
    for f in facts:
        if f["kind"] == "item":
            vals = []
            for v in f["values"]:
                info = described.get(v["qid"])
                if info:
                    nv = {**v, "text": info["label"], "is_human": info.get("is_human", False)}
                    if f["category"] == "work" and info.get("year") and not nv.get("start_year"):
                        nv["start_year"] = info["year"]  # e.g. release year of each film in a series
                    vals.append(nv)
            if not vals:
                continue
            f = {**f, "values": vals}
        out.append(f)
    return out


def value_text(v: dict) -> str:
    t = v["text"]
    if v.get("start_year") and v.get("end_year"):
        t += f" ({v['start_year']}–{v['end_year']})"
    elif v.get("start_year"):
        t += f" ({v['start_year']})"
    return t


def fact_line(f: dict) -> str:
    return f"{f['label']}: " + ", ".join(value_text(v) for v in f["values"])
