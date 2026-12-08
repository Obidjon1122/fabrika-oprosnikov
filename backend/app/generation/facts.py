"""Stage 'facts': turn raw materials into atomic, citable facts.

Each fact keeps: the Source id, the exact snippet (verbatim from Source.text) and structured data
that question templates need (year, number, entity labels, image ids...).
"""
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date

from ..textutil import MONTHS_GEN, MONTHS_NOM, display_name, normalize, split_sentences, strip_parenthetical, years_in

MONTH_WORDS = set(MONTHS_GEN) | set(MONTHS_NOM) | {"год", "года", "году", "годах", "годы"}


@dataclass
class Mat:
    id: int
    kind: str
    title: str
    url: str
    text: str
    meta: dict = field(default_factory=dict)

    @classmethod
    def from_row(cls, s) -> "Mat":
        return cls(id=s.id, kind=s.kind, title=s.title, url=s.url, text=s.text or "", meta=dict(s.meta or {}))


class Material:
    """All materials of one topic, grouped by kind."""

    def __init__(self, topic_title: str, sources: list[Mat], lang: str = "ru"):
        self.lang = lang
        self.title = topic_title
        self.label = display_name(topic_title)
        self.short = strip_parenthetical(topic_title)
        self.by_id = {s.id: s for s in sources}
        self.summary = next((s for s in sources if s.kind == "summary"), None)
        self.sections = [s for s in sources if s.kind == "section"]
        self.wikidata = next((s for s in sources if s.kind == "wikidata"), None)
        self.images = [s for s in sources if s.kind == "image"]
        self.related = [s for s in sources if s.kind == "related"]
        self.is_human = bool((self.summary.meta if self.summary else {}).get("is_human") or
                             (self.wikidata.meta if self.wikidata else {}).get("is_human"))

    def cyr_ok(self, s: str) -> bool:
        return self.lang != "ru" or bool(re.search(r"[а-яё]", (s or "").lower()))


def _h(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


_YEAR_CONTEXT_AFTER = re.compile(r"^\s*(год|г\.|гг\.|года|году|-х|–|—|-\d|\)|,|\.|\s+и\s+\d)", re.I)
_YEAR_CONTEXT_BEFORE = re.compile(r"(\bв|\bс|\bдо|\bпо|\bк|\bот|\(|–|—|\bin|\bsince|\bby)\s*$", re.I)
_NUM_RE = re.compile(
    r"(?<![\d.,\w])(\d{1,3}(?:[  ]\d{3})+|\d+(?:,\d+)?)\s*"
    r"(млрд|млн|тыс\.|тысяч\w*|%|процент\w*|человек|сер(?:ий|ии|ия)|сезон\w*|эпизод\w*|минут\w*|"
    r"фильм\w*|книг\w*|роман\w*|наград\w*|номинаци\w*|матч\w*|гол\w*|голов|раз\b|км|метр\w*|"
    r"рубл\w*|доллар\w*|долл\.|евро|зрител\w*|просмотр\w*|выпуск\w*|част\w*|глав\w*)",
    re.I,
)


def _is_year_like(sentence: str, y: int) -> bool:
    for m in re.finditer(rf"(?<![\d.,]){y}(?![\d,])", sentence):
        before, after = sentence[max(0, m.start() - 12): m.start()], sentence[m.end(): m.end() + 8]
        if _YEAR_CONTEXT_AFTER.match(after) or _YEAR_CONTEXT_BEFORE.search(before):
            return True
    return False


def _source_kind(m: Mat) -> str:
    if m.kind == "summary" or (m.kind == "section" and m.meta.get("is_lead")):
        return "lead"
    if m.kind == "image":
        return "media"
    return m.kind  # section | wikidata


def _base_difficulty(m: Mat) -> int:
    if _source_kind(m) == "lead":
        return 1
    idx = int(m.meta.get("index", 0))
    return 2 if idx <= 4 else 3


def extract_facts(mat: Material, max_sentence_facts: int = 140) -> list[dict]:
    facts: list[dict] = []
    this_year = date.today().year
    seen_sent: set[str] = set()

    # ---- sentences with years / numbers (summary + sections)
    text_sources = ([mat.summary] if mat.summary else []) + mat.sections
    n_sent = 0
    for m in text_sources:
        for sent in split_sentences(m.text):
            if n_sent >= max_sentence_facts:
                break
            if not (45 <= len(sent) <= 320) or sent.startswith(("Краткое описание:",)):
                continue
            key = _h(sent.lower())
            if key in seen_sent:
                continue
            seen_sent.add(key)
            base = {"source_id": m.id, "source_kind": _source_kind(m), "section": m.title,
                    "section_index": int(m.meta.get("index", 0)), "difficulty": _base_difficulty(m), "snippet": sent}
            ys = [y for y in dict.fromkeys(years_in(sent)) if y <= this_year + 1 and _is_year_like(sent, y)]
            if 1 <= len(ys) <= 2:
                facts.append({**base, "key": f"sent:{key}", "type": "year_sentence", "years": ys})
                n_sent += 1
                continue
            nm = _NUM_RE.search(sent)
            if nm and not years_in(nm.group(1)):
                raw = nm.group(1)
                try:
                    value = float(raw.replace(" ", "").replace(" ", "").replace(",", "."))
                except ValueError:
                    continue
                if value >= 2:
                    facts.append({**base, "key": f"sent:{key}", "type": "number_sentence", "number_text": raw,
                                  "value": value, "unit": nm.group(2), "difficulty": max(base["difficulty"], 2)})
                    n_sent += 1

    # ---- definition: first sentence of the summary ("X — это ...")
    if mat.summary:
        body = "\n".join(l for l in mat.summary.text.split("\n") if not l.startswith("Краткое описание:"))
        sents = split_sentences(body)
        if sents and " — " in sents[0]:
            definition = sents[0].split(" — ", 1)[1].strip().rstrip(".")
            if len(definition) >= 20:
                facts.append({"key": "def:summary", "type": "definition", "source_id": mat.summary.id,
                              "source_kind": "lead", "section": mat.summary.title, "section_index": 0,
                              "difficulty": 1, "snippet": sents[0], "definition": definition})
        desc = mat.summary.meta.get("description")
        if desc and len(desc) >= 8:
            facts.append({"key": "desc:summary", "type": "description", "source_id": mat.summary.id,
                          "source_kind": "lead", "section": mat.summary.title, "section_index": 0,
                          "difficulty": 1, "snippet": f"Краткое описание: {desc}", "description": desc})

    # ---- Wikidata structured facts
    if mat.wikidata:
        lines = mat.wikidata.text.split("\n")
        for f, line in zip(mat.wikidata.meta.get("facts", []), lines):
            base = {"source_id": mat.wikidata.id, "source_kind": "wikidata", "section": "Wikidata",
                    "section_index": 0, "snippet": line, "pid": f["pid"], "label": f["label"], "category": f["category"]}
            vals = f["values"]
            if f["kind"] == "time":
                years = {v["year"] for v in vals}
                if len(years) == 1:  # ambiguous dates (several different years) are skipped
                    facts.append({**base, "key": f"wd:{f['pid']}", "type": "wd_date", "year": vals[0]["year"],
                                  "value_text": vals[0]["text"], "difficulty": 2})
            elif f["kind"] == "item":
                facts.append({**base, "key": f"wd:{f['pid']}", "type": "wd_item",
                              "values": [v["text"] for v in vals], "is_human": [bool(v.get("is_human")) for v in vals],
                              "difficulty": 2})
                dated = [v for v in vals if v.get("start_year")]
                years = {v["start_year"] for v in dated}
                if len(years) >= 3:
                    facts.append({**base, "key": f"wdlist:{f['pid']}", "type": "wd_dated_list",
                                  "items": [{"text": v["text"], "year": v["start_year"]} for v in dated],
                                  "difficulty": 2})
            elif f["kind"] == "quantity" and len(vals) == 1:
                facts.append({**base, "key": f"wd:{f['pid']}", "type": "wd_quantity", "amount": vals[0]["amount"],
                              "value_text": vals[0]["text"], "difficulty": 3})

    # ---- sentences that name a known person / entity (works for articles without dates)
    lex = entity_lexicon(mat)
    n_ent = 0
    for m in text_sources:
        for sent in split_sentences(m.text):
            if n_ent >= 60:
                break
            if not (40 <= len(sent) <= 300) or sent.startswith("Краткое описание:"):
                continue
            hit = find_entity(sent, lex, mat)
            if not hit or not _has_context(hit["masked"]):
                continue
            n_ent += 1
            facts.append({"key": f"sent:{_h(sent.lower())}", "type": "entity_sentence", "source_id": m.id,
                          "source_kind": _source_kind(m), "section": m.title, "section_index": int(m.meta.get("index", 0)),
                          "difficulty": _base_difficulty(m), "snippet": sent, **hit})

    # ---- related articles with a Wikidata year (for ordering)
    for human in (True, False):
        dated = []
        for r in mat.related:
            m_year = re.match(rf"{re.escape(r.title)} \((\d{{3,4}})\) — ", r.text)
            if m_year and bool(r.meta.get("is_human")) == human and mat.cyr_ok(r.title):
                dated.append({"text": r.meta.get("label") or r.title, "year": int(m_year.group(1)), "source_id": r.id,
                              "line": f"{r.title} ({m_year.group(1)})"})
        if len({d["year"] for d in dated}) >= 3:
            facts.append({"key": f"related_years:{int(human)}", "type": "related_years", "source_id": dated[0]["source_id"],
                          "source_kind": "wikidata", "section": "Похожие статьи", "section_index": 0, "difficulty": 3,
                          "snippet": "\n".join(d["line"] for d in dated), "items": dated, "is_human": human})

    # ---- images (Commons) with a known subject
    seen_labels: set[str] = set()
    article = normalize(" ".join(x.text for x in text_sources))
    for m in mat.images:
        label = clean_label(m.meta.get("label"))
        if not label or label.lower() in seen_labels:
            continue
        rel = m.meta.get("relation", "")
        if rel == "похожая статья" and not (_mentioned(label, article, bool(m.meta.get("is_human")))
                                             or _shares_stem(label, mat.short)):
            continue  # search-similar article, never mentioned and of another kind: too weak a link
        seen_labels.add(label.lower())
        diff = 1 if m.meta.get("is_topic") else (3 if rel == "иллюстрация из статьи" else 2)
        facts.append({"key": f"img:{_h(label.lower())}", "type": "image", "source_id": m.id, "source_kind": "media",
                      "section": "Медиа", "section_index": 0, "difficulty": diff,
                      "snippet": f"На изображении: {label}", "label": label, "is_human": bool(m.meta.get("is_human")),
                      "relation": rel, "is_topic": bool(m.meta.get("is_topic")), "qid": m.meta.get("qid")})
    return facts


def entity_lexicon(mat: Material) -> dict:
    """Known names from Wikidata values, pictured entities and related articles.
    person/other — labels; cat — category of each non-person label: the Wikidata category
    (place, country, occupation, ...) or 'related' for related articles and pictured entities."""
    lex: dict = {"person": [], "other": [], "cat": {}}
    topic_stems = {w[:5].lower() for w in re.findall(r"\w+", mat.label) if len(w) >= 4}

    def add(label: str, human: bool, category: str) -> None:
        if not label or not mat.cyr_ok(label) or len(label) > 60:
            return
        words = re.findall(r"\w+", label)
        if human and words and words[-1][:5].lower() in topic_stems:
            return  # the topic person itself is not a 'who is missing' answer
        if not human and label.lower() == mat.short.lower():
            return
        lex["person" if human else "other"].append(label)
        if not human:
            lex["cat"].setdefault(label, category)

    wd_cat: dict[str, str] = {}  # Wikidata property label -> category («Награды» -> award)
    if mat.wikidata:
        for f in mat.wikidata.meta.get("facts", []):
            wd_cat[f["label"]] = f.get("category") or "other"
            if f["kind"] == "item":
                for v in f["values"]:
                    add(v["text"], bool(v.get("is_human")), f.get("category") or "other")
    for im in mat.images:
        if im.meta.get("label") and not im.meta.get("is_topic"):
            rel = im.meta.get("relation", "")
            cat = "related" if rel == "похожая статья" else wd_cat.get(rel, "article_image")
            add(clean_label(im.meta["label"]), bool(im.meta.get("is_human")), cat)
    for r in mat.related:
        add(r.meta.get("label") or r.title, bool(r.meta.get("is_human")), "related")
    lex["person"] = list(dict.fromkeys(lex["person"]))
    lex["other"] = list(dict.fromkeys(lex["other"]))
    return lex


def clean_label(label: str | None) -> str:
    """Commons descriptions often end with a period: «Премия ФСБ.» -> «Премия ФСБ» (initials are kept)."""
    label = (label or "").strip()
    if label.endswith(".") and not re.search(r"(?:^|\s)\w\.$", label):
        label = label[:-1].rstrip()
    return label


def _mentioned(label: str, article_norm: str, human: bool) -> bool:
    if human:
        sn = surname(label)
        return len(sn) >= 4 and normalize(sn[: max(4, len(sn) - 2)]) in article_norm
    return normalize(label) in article_norm


def _shares_stem(a: str, b: str) -> bool:
    """«Крушение на станции Каменская» ~ «Крушение на перегоне Ерал — Симская» (same kind of thing)."""
    stems = lambda x: {w[:5].lower() for w in re.findall(r"[^\W\d_]+", x) if len(w) >= 5}  # noqa: E731
    return bool(stems(a) & stems(b))


def _has_context(masked: str) -> bool:
    """«____ (4 сентября 1974).» cannot be answered: keep sentences with at least 4 meaningful words."""
    rest = masked.replace("____", " ")
    words = [w for w in re.findall(r"[^\W\d_]+", rest) if len(w) >= 3 and w.lower() not in MONTH_WORDS]
    return len(words) >= 4


def surname(label: str) -> str:
    words = re.findall(r"[\w-]+", label)
    return words[-1] if words else label


def find_entity(sent: str, lex: dict, mat: Material) -> dict | None:
    """Find a known name in the sentence. Persons are matched by surname stem (handles Russian case
    endings: «Бортко», «Миркурбанова»); other entities by exact text. Distractors are chosen later by
    the generator (same category, never a true value of the topic, never a word of the sentence)."""
    for label in lex["person"]:
        sn = surname(label)
        if len(sn) < 4:
            continue
        stem = sn[: max(4, len(sn) - 2)]
        m = re.search(rf"(?<![\w-]){re.escape(stem)}\w*", sent)
        if m:
            pool = [surname(x) for x in lex["person"] if surname(x) != sn]
            return {"answer": sn, "token": m.group(0), "masked": sent[: m.start()] + "____" + sent[m.end():],
                    "category": "person", "is_human": True, "pool": list(dict.fromkeys(pool))}
    for label in lex["other"]:
        if len(label) < 4:
            continue
        m = re.search(rf"(?<!\w){re.escape(label)}(?!\w)", sent)
        if m:
            cat = lex["cat"].get(label, "related")
            pool = [x for x in lex["other"] if x != label and lex["cat"].get(x) == cat]
            return {"answer": label, "token": m.group(0), "masked": sent[: m.start()] + "____" + sent[m.end():],
                    "category": cat, "is_human": False, "pool": pool}
    return None


def fact_stats(facts: list[dict]) -> dict:
    out: dict[str, int] = {}
    for f in facts:
        out[f["type"]] = out.get(f["type"], 0) + 1
    return out


FACT_TYPE_LABELS = {
    "year_sentence": "предложений с датами",
    "number_sentence": "предложений с числами",
    "definition": "определение темы",
    "description": "краткое описание",
    "wd_date": "дат Wikidata",
    "wd_item": "связей Wikidata",
    "wd_dated_list": "списков с датами (Wikidata)",
    "wd_quantity": "чисел Wikidata",
    "image": "изображений с подписью",
    "entity_sentence": "предложений с именами",
    "related_years": "связанных статей с датами",
}
