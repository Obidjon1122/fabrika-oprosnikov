"""Source materials for a topic: Wikipedia text by sections, Wikidata facts, Commons images, similar articles.

Every material becomes a Source row with a verifiable URL (article permalink with oldid,
Wikidata entity page, Commons file page) — questions point to these rows.
"""
import asyncio
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Source, Topic, utcnow
from ..sources import commons, wikidata, wikipedia
from ..sources.http import SourceError, make_client
from ..textutil import display_name, strip_parenthetical
from .snapshot import snapshot_materials

# Facts whose entity values are good "who/what is in the picture" subjects.
IMAGE_RELATION_PIDS = ["P161", "P57", "P58", "P86", "P162", "P50", "P175", "P170", "P26", "P40", "P22", "P25", "P527", "P144"]
MAX_IMAGES = 26


async def collect_materials(lang: str, title: str) -> list[dict]:
    """Fetch everything for one topic from live APIs and return Source-like dicts."""
    async with make_client() as client:
        page, summ = await asyncio.gather(
            wikipedia.page_text(client, lang, title), wikipedia.summary(client, lang, title)
        )
        title = page["title"]
        qid = page.get("wikibase_item") or summ.get("wikibase_item")

        async def _none():
            return None

        ent_r, similar_r, art_imgs_r = await asyncio.gather(
            wikidata.entity(client, qid, lang) if qid else _none(),
            wikipedia.similar(client, lang, title, limit=10),
            wikipedia.article_images(client, lang, title),
            return_exceptions=True,
        )
        notes: list[str] = []
        facts, extra = [], {"image": None, "is_human": False, "instance_of": []}
        if isinstance(ent_r, Exception):
            notes.append(f"Wikidata недоступна: {ent_r}")
        elif ent_r:
            facts, extra = wikidata.extract_facts(ent_r)
        similar_list = [] if isinstance(similar_r, Exception) else [s for s in similar_r if s["title"] != title]
        if isinstance(similar_r, Exception):
            notes.append(f"Похожие статьи недоступны: {similar_r}")
        art_imgs = [] if isinstance(art_imgs_r, Exception) else art_imgs_r

        ref_qids = [v["qid"] for f in facts if f["kind"] == "item" for v in f["values"]]
        ref_qids += [s["qid"] for s in similar_list if s.get("qid")]
        described = {}
        try:
            described = await wikidata.describe(client, ref_qids, lang)
        except SourceError as e:
            notes.append(f"Не удалось получить подписи Wikidata: {e}")
        facts = wikidata.fill_labels(facts, described)

        # ---- image candidates: (file, label, relation, qid, is_human, is_topic)
        topic_label = display_name(title)
        img_cands: list[dict] = []
        main_file = extra.get("image") or page.get("page_image_free")
        if main_file:
            img_cands.append({"file": main_file, "label": topic_label, "relation": "сама тема",
                              "qid": qid, "is_human": extra.get("is_human", False), "is_topic": True})
        for f in facts:
            if f["pid"] not in IMAGE_RELATION_PIDS:
                continue
            for v in f["values"]:
                info = described.get(v["qid"]) or {}
                if info.get("image"):
                    img_cands.append({"file": info["image"], "label": info["label"], "relation": f["label"],
                                      "qid": v["qid"], "is_human": info.get("is_human", False), "is_topic": False})
        for s in similar_list:
            info = described.get(s.get("qid") or "") or {}
            file = info.get("image") or s.get("pageimage")
            if file:
                img_cands.append({"file": file, "label": display_name(s["title"]), "relation": "похожая статья",
                                  "qid": s.get("qid"), "is_human": info.get("is_human", False), "is_topic": False})
        for name in art_imgs[:10]:
            img_cands.append({"file": name, "label": None, "relation": "иллюстрация из статьи",
                              "qid": None, "is_human": False, "is_topic": False})
        seen, uniq = set(), []
        for c in img_cands:
            key = commons.norm_file(c["file"])
            if key in seen:
                continue
            seen.add(key)
            uniq.append({**c, "file": key})
        uniq = uniq[:MAX_IMAGES]
        infos = {}
        if uniq:
            try:
                infos = await commons.image_infos(client, [c["file"] for c in uniq])
            except SourceError as e:
                notes.append(f"Commons недоступен: {e}")

    # ---- build Source dicts
    out: list[dict] = []
    rev = page.get("lastrevid")
    pos = 0

    def add(kind, stitle, url, text, meta):
        nonlocal pos
        out.append({"kind": kind, "title": stitle, "url": url, "text": text, "meta": meta, "position": pos})
        pos += 1

    summary_text = summ.get("extract", "")
    if summ.get("description"):
        summary_text = f"Краткое описание: {summ['description']}.\n{summary_text}"
    add("summary", "Краткое описание статьи", wikipedia.page_url(lang, title, oldid=rev), summary_text,
        {"description": summ.get("description"), "revision": rev, "label": topic_label,
         "is_human": extra.get("is_human", False), "notes": notes, "page_url": wikipedia.page_url(lang, title)})
    for i, sec in enumerate(wikipedia.split_sections(page["extract"])):
        add("section", sec["path"], wikipedia.page_url(lang, title, oldid=rev, anchor=sec["anchor"]), sec["text"],
            {"level": sec["level"], "index": i, "revision": rev, "is_lead": sec["anchor"] is None})
    if facts:
        lines = [wikidata.fact_line(f) for f in facts]
        add("wikidata", f"Wikidata: {topic_label} ({qid})", f"https://www.wikidata.org/wiki/{qid}", "\n".join(lines),
            {"qid": qid, "facts": facts, "is_human": extra.get("is_human", False), "instance_of": extra.get("instance_of")})
    for c in uniq:
        info = infos.get(c["file"])
        if not info:
            continue
        label = c["label"]
        if not label:
            desc = info.get("description") or ""
            if (lang == "ru" and not re.search(r"[а-яё]", desc.lower())) or len(desc) > 90:
                label = None
            else:
                label = desc or None
        text = (f"На изображении: {label}. " if label else "Изображение из статьи. ") + f"Связь с темой: {c['relation']}."
        if info.get("description"):
            text += f" Описание файла: {info['description']}"
        add("image", label or info["file"], info["file_page"], text,
            {**info, "label": label, "relation": c["relation"], "qid": c["qid"], "is_human": c["is_human"],
             "is_topic": c["is_topic"], "entity_url": f"https://www.wikidata.org/wiki/{c['qid']}" if c["qid"] else None})
    for s in similar_list:
        info = described.get(s.get("qid") or "") or {}
        year_part = f" ({info['year']})" if info.get("year") else ""
        add("related", s["title"], s["url"],
            f"{s['title']}{year_part} — {s['description'] or info.get('description') or ''}. {s['extract']}".strip(),
            {"qid": s.get("qid"), "label": display_name(s["title"]), "short": strip_parenthetical(s["title"]),
             "description": s["description"] or info.get("description") or "", "is_human": info.get("is_human", False),
             "year": info.get("year")})
    return out


def current_sources(db: Session, topic_id: int) -> list[Source]:
    return list(db.scalars(
        select(Source).where(Source.topic_id == topic_id, Source.stale.is_(False)).order_by(Source.position)
    ))


def store_materials(db: Session, topic: Topic, items: list[dict], data_source: str) -> list[Source]:
    # Old rows are kept (questions may reference them) but marked stale.
    db.query(Source).filter(Source.topic_id == topic.id, Source.stale.is_(False)).update({Source.stale: True})
    now = utcnow()
    rows = []
    for it in items:
        s = Source(topic_id=topic.id, kind=it["kind"], title=it["title"][:500], url=it["url"], text=it.get("text", ""),
                   meta=it.get("meta", {}), position=it.get("position", 0), data_source=data_source, retrieved_at=now)
        db.add(s)
        rows.append(s)
    db.commit()
    return rows


async def ensure_materials(db: Session, topic: Topic, force: bool = False) -> tuple[list[Source], str | None]:
    """Return current materials, fetching them if needed. Second value: a warning to show (e.g. cache used)."""
    existing = current_sources(db, topic.id)
    if existing and not force:
        return existing, None
    if settings.data_mode == "offline":
        cached = snapshot_materials(topic.title)
        if not cached:
            raise SourceError("Снимок данных", "для этой темы нет сохранённых материалов (офлайн-режим)")
        return store_materials(db, topic, cached, "cache"), "Материалы из сохранённого снимка (офлайн-режим)"
    try:
        items = await collect_materials(topic.lang, topic.title)
        return store_materials(db, topic, items, "live"), None
    except SourceError as e:
        cached = snapshot_materials(topic.title) if settings.data_mode == "auto" else None
        if cached:
            return store_materials(db, topic, cached, "cache"), f"Источник недоступен ({e}); использован снимок"
        raise
