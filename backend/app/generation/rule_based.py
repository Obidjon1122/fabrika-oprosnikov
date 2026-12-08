"""Rule-based question generator — works without any API key.

Templates turn citable facts into questions of four mechanics:
  mcq        — multiple choice (cloze with a hidden year/number, Wikidata facts, "who/what is it")
  image      — guess by picture (who/what is in the Commons photo; or pick the right photo)
  truefalse  — statement is the original sentence or a copy with one changed date/number/value
  ordering   — put dated events / items in chronological order

Each candidate carries source_ids + support_snippet (verbatim text from the source) so the
validator can check it, and a fact 'key' so the five quizzes do not reuse the same fact.
"""
import random
import re
from datetime import date

from ..textutil import normalize, short
from .facts import Material

CURATED = {
    "ru": {
        "country": ["Россия", "СССР", "США", "Великобритания", "Франция", "Германия", "Италия", "Испания", "Китай",
                    "Япония", "Канада", "Украина", "Грузия", "Казахстан", "Польша", "Индия", "Турция", "Бразилия"],
        "place": ["Москва", "Санкт-Петербург", "Киев", "Тбилиси", "Минск", "Баку", "Казань", "Новосибирск",
                  "Екатеринбург", "Париж", "Лондон", "Берлин", "Нью-Йорк", "Лос-Анджелес", "Рим", "Варшава"],
        "occupation": ["актёр", "политик", "писатель", "кинорежиссёр", "певец", "футболист", "журналист", "физик",
                       "военный", "художник", "композитор", "предприниматель", "дипломат", "юрист"],
        "genre": ["драма", "комедия", "боевик", "триллер", "научная фантастика", "мелодрама", "детектив",
                  "фильм ужасов", "документальный фильм", "исторический фильм", "мюзикл", "вестерн"],
    },
    "en": {
        "country": ["Russia", "Soviet Union", "United States", "United Kingdom", "France", "Germany", "Italy", "Spain",
                    "China", "Japan", "Canada", "India", "Brazil", "Australia", "Mexico"],
        "place": ["London", "Paris", "New York City", "Los Angeles", "Berlin", "Rome", "Moscow", "Chicago", "Madrid"],
        "occupation": ["actor", "politician", "writer", "film director", "singer", "footballer", "journalist",
                       "physicist", "painter", "composer", "businessperson"],
        "genre": ["drama", "comedy", "action film", "thriller", "science fiction", "romance", "crime film",
                  "horror film", "documentary", "musical"],
    },
}

WD_TEMPLATES = {
    "P57": "Кто режиссёр «{t}»?",
    "P58": "Кто сценарист «{t}»?",
    "P86": "Кто композитор «{t}»?",
    "P162": "Кто продюсер «{t}»?",
    "P50": "Кто автор «{t}»?",
    "P175": "Кто исполнитель «{t}»?",
    "P170": "Кто создатель «{t}»?",
    "P161": "Кто из этих людей снимался в «{t}»?",
    "P495": "Какая страна производства у «{t}»?",
    "P17": "В какой стране находится «{t}»?",
    "P136": "Какой жанр указан для «{t}»?",
    "P449": "Где выходит «{t}»?",
    "P144": "На чём основано «{t}»?",
    "P19": "Где родился(-ась) {t}?",
    "P20": "Где умер(-ла) {t}?",
    "P27": "Гражданство какой страны было у персоны «{t}»?",
    "P106": "Чем занимается или занимался(-ась) {t}?",
    "P102": "В какой партии состоял(а) {t}?",
    "P69": "Где учился(-ась) {t}?",
    "P54": "За какую команду выступал(а) {t}?",
    "P641": "Каким видом спорта занимается {t}?",
    "P26": "Кто супруг(а) персоны «{t}»?",
    "P22": "Кто отец персоны «{t}»?",
    "P25": "Кто мать персоны «{t}»?",
}
WD_DATE_TEMPLATES = {
    "P569": "В каком году родился(-ась) {t}?",
    "P570": "В каком году умер(-ла) {t}?",
    "P571": "В каком году основан(о) или создан(о) «{t}»?",
    "P577": "В каком году вышло «{t}»?",
    "P580": "В каком году начался(-ась) «{t}»?",
    "P582": "В каком году завершился(-ась) «{t}»?",
}
WD_QTY_TEMPLATES = {
    "P1113": "Сколько эпизодов в «{t}»?",
    "P2437": "Сколько сезонов у «{t}»?",
    "P2047": "Какова продолжительность «{t}» (в минутах)?",
    "P1082": "Каково население: {t}?",
    "P1971": "Сколько детей было у персоны «{t}»?",
}
WD_LIST_TEMPLATES = {
    "P527": "Расположите части «{t}» по году выхода — от ранних к поздним",
    "P39": "Расположите должности персоны «{t}» по году начала — от ранних к поздним",
    "P166": "Расположите награды персоны «{t}» по году получения — от ранних к поздним",
}

OPTION_IDS = "abcdef"


def option_key(text: str) -> str:
    """Duplicate detection for options: 'Владимир Бортко' == 'Владимир Владимирович Бортко'."""
    n = normalize(text)
    words = n.split()
    if 2 <= len(words) <= 4 and all(w[:1].isalpha() for w in words):
        return f"{words[0]} {words[-1]}"
    return n


class Gen:
    def __init__(self, mat: Material, facts: list[dict], seed: int = 0):
        self.mat = mat
        self.facts = facts
        self.rng = random.Random(seed)
        self.max_year = date.today().year + 1
        self.lang = mat.lang if mat.lang in CURATED else "ru"

    # ------------------------------------------------------------------ helpers
    def _mcq(self, correct: str, distractors: list[str], n: int = 4) -> tuple[list[dict], str] | None:
        uniq, seen = [], {option_key(correct)}
        for d in distractors:
            k = option_key(d)
            if d and k and k not in seen:
                seen.add(k)
                uniq.append(d)
        if len(uniq) < n - 1:
            return None
        picked = self.rng.sample(uniq, n - 1) + [correct]
        self.rng.shuffle(picked)
        options = [{"id": OPTION_IDS[i], "text": t} for i, t in enumerate(picked)]
        answer = options[picked.index(correct)]["id"]
        return options, answer

    def _year_distractors(self, year: int, difficulty: int, n: int = 3) -> list[int]:
        spans = {1: range(4, 26), 2: range(2, 11), 3: range(1, 5)}[max(1, min(3, difficulty))]
        cands = [year + s * d for d in spans for s in (-1, 1)]
        cands = [c for c in cands if c <= max(self.max_year, year) and c > 0]
        self.rng.shuffle(cands)
        out = []
        for c in cands:
            if c not in out and c != year:
                out.append(c)
            if len(out) >= n:
                break
        return out

    def _num_variants(self, value: float, raw: str, n: int = 3) -> list[str]:
        decimals = len(raw.split(",")[1]) if "," in raw else 0
        out: list[str] = []
        factors = [0.5, 0.7, 1.3, 1.5, 2.0, 3.0, 0.4, 2.5]
        self.rng.shuffle(factors)
        for f in factors:
            v = value * f
            txt = (f"{v:.{decimals}f}".replace(".", ",") if decimals else
                   f"{int(round(v)):,}".replace(",", " " if " " in raw or " " in raw else ""))
            if normalize(txt) != normalize(raw) and txt not in out and float(v) > 0:
                out.append(txt)
            if len(out) >= n:
                break
        return out

    def _mask_years(self, s: str, year: int, mask: str = "____") -> str:
        return re.sub(rf"(?<![\d.,]){year}(?![\d,])", mask, s)

    def _base(self, f: dict, mechanic: str, prompt: str, options, answer, explanation: str,
              difficulty: int | None = None, image_source_id: int | None = None, extra_sources: list[int] | None = None,
              snippet: str | None = None) -> dict:
        return {
            "mechanic": mechanic, "difficulty": difficulty or f["difficulty"], "prompt": prompt, "options": options,
            "answer": answer, "explanation": explanation, "support_snippet": snippet or f["snippet"],
            "source_ids": [f["source_id"]] + [i for i in (extra_sources or []) if i != f["source_id"]],
            "image_source_id": image_source_id,
            "tags": {"fact_key": f["key"], "source_kind": f["source_kind"], "section": f.get("section", ""),
                     "section_index": f.get("section_index", 0), "template": "", "origin": "rule"},
        }

    def _related_labels(self, human: bool | None = None) -> list[str]:
        out = []
        for r in self.mat.related:
            lab = r.meta.get("label") or r.title
            if human is not None and bool(r.meta.get("is_human")) != human:
                continue
            if self.mat.cyr_ok(lab) and normalize(lab) != normalize(self.mat.label):
                out.append(lab)
        return out

    def _category_pool(self, category: str, exclude: set[str], human: bool | None = None) -> list[str]:
        pool: list[str] = []
        for f in self.facts:
            if f["type"] == "wd_item" and f["category"] == category:
                pool += f["values"]
        if category == "person":
            pool += self._related_labels(human=True)
            pool += [f["label"] for f in self.facts if f["type"] == "image" and f["is_human"]]
        if category == "work":
            pool += self._related_labels(human=False)
        pool += CURATED[self.lang].get(category, [])
        ex = [normalize(e) for e in exclude if e]

        def overlaps(p: str) -> bool:
            n = normalize(p)
            return any(n == e or (len(n) >= 4 and n in e) or (len(e) >= 4 and e in n) for e in ex)

        return [p for p in dict.fromkeys(pool) if not overlaps(p) and self.mat.cyr_ok(p)]

    # ------------------------------------------------------------------ templates
    def from_year_sentence(self, f: dict) -> list[dict]:
        out = []
        year = f["years"][0]
        sent = f["snippet"]
        d = f["difficulty"]
        # MCQ cloze
        masked = self._mask_years(sent, year)
        visible = set(f["years"]) - {year}
        opts = self._mcq(str(year), [str(y) for y in self._year_distractors(year, d, n=6) if y not in visible][:3])
        if opts and masked != sent:
            q = self._base(f, "mcq", f"Какой год пропущен? «{masked}»", *opts,
                           f"В источнике: «{sent}»", difficulty=d)
            q["tags"]["template"] = "cloze_year"
            out.append(q)
        # True / false: original or with a shifted year
        truthful = self.rng.random() < 0.5
        if truthful:
            stmt, expl = sent, f"Верно. Источник: «{sent}»"
        else:
            fake = self._year_distractors(year, d, n=1)
            if not fake:
                return out
            stmt = self._mask_years(sent, year, str(fake[0]))
            expl = f"Неверно: в источнике указан {year} год, а не {fake[0]}. «{sent}»"
        q = self._base(f, "truefalse", f"Правда или вымысел? «{stmt}»", [], truthful, expl, difficulty=d)
        q["tags"]["template"] = "tf_year"
        out.append(q)
        return out

    def from_number_sentence(self, f: dict) -> list[dict]:
        out = []
        sent, raw = f["snippet"], f["number_text"]
        variants = self._num_variants(f["value"], raw)
        if len(variants) < 3:
            return out
        masked = sent.replace(raw, "____", 1)
        opts = self._mcq(raw, variants)
        if opts:
            q = self._base(f, "mcq", f"Какое число пропущено? «{masked}»", *opts, f"В источнике: «{sent}»")
            q["tags"]["template"] = "cloze_number"
            out.append(q)
        truthful = self.rng.random() < 0.5
        stmt = sent if truthful else sent.replace(raw, variants[0], 1)
        expl = f"Верно. «{sent}»" if truthful else f"Неверно: в источнике {raw}, а не {variants[0]}. «{sent}»"
        q = self._base(f, "truefalse", f"Правда или вымысел? «{stmt}»", [], truthful, expl)
        q["tags"]["template"] = "tf_number"
        out.append(q)
        return out

    def from_definition(self, f: dict) -> list[dict]:
        # hide words of the topic name inside the definition
        definition = f["definition"]
        stems = {w[:5].lower() for w in re.findall(r"\w+", self.mat.label) if len(w) >= 4}
        masked = re.sub(r"\w+", lambda m: "…" if m.group(0)[:5].lower() in stems else m.group(0), definition)
        distractors = self._related_labels(human=self.mat.is_human) or self._related_labels()
        opts = self._mcq(self.mat.label, distractors)
        if not opts:
            return []
        who = "О ком" if self.mat.is_human else "О чём"
        q = self._base(f, "mcq", f"{who} идёт речь: «{short(masked, 260)}»?", *opts,
                       f"Так Википедия определяет тему: «{f['snippet']}»", difficulty=1)
        q["tags"]["template"] = "who_is_it"
        return [q]

    def from_description(self, f: dict) -> list[dict]:
        distractors = [r.meta.get("description", "") for r in self.mat.related]
        distractors = [d for d in distractors if d and self.mat.cyr_ok(d) and len(d) <= 140]
        opts = self._mcq(f["description"], distractors)
        if not opts:
            return []
        q = self._base(f, "mcq", f"Какое краткое описание относится к теме «{self.mat.label}»?", *opts,
                       f"Краткое описание из Википедии/Wikidata: «{f['description']}»", difficulty=1)
        q["tags"]["template"] = "description"
        out = [q]
        truthful = self.rng.random() < 0.5
        shown = f["description"] if truthful else self.rng.choice(distractors)
        tf = self._base(f, "truefalse", f"Правда или вымысел? «{self.mat.label}» — {shown}.", [], truthful,
                        ("Верно. " if truthful else f"Неверно: это описание другой статьи. ")
                        + f"Краткое описание темы: «{f['description']}»", difficulty=1)
        tf["tags"].update(template="tf_description", fact_key="desc:tf")
        out.append(tf)
        return out

    def from_wd_date(self, f: dict) -> list[dict]:
        tpl = WD_DATE_TEMPLATES.get(f["pid"])
        if not tpl:
            return []
        year = f["year"]
        t = self.mat.label if self.mat.is_human else self.mat.short
        d = 1 if self.mat.summary and str(year) in self.mat.summary.text else 2
        out = []
        opts = self._mcq(str(year), [str(y) for y in self._year_distractors(year, d)])
        if opts:
            q = self._base(f, "mcq", tpl.format(t=t), *opts, f"Wikidata: {f['snippet']}", difficulty=d)
            q["tags"]["template"] = "wd_date"
            out.append(q)
        truthful = self.rng.random() < 0.5
        shown = year if truthful else self._year_distractors(year, 2, n=1)[0]
        stmt = f"{f['label']} ({t}) — {shown} год."
        q = self._base(f, "truefalse", f"Правда или вымысел? {stmt}", [], truthful,
                       ("Верно. " if truthful else f"Неверно, правильно — {year}. ") + f"Wikidata: {f['snippet']}",
                       difficulty=d)
        q["tags"]["template"] = "tf_wd_date"
        out.append(q)
        return out

    def from_wd_item(self, f: dict) -> list[dict]:
        out = []
        values = f["values"]
        t = self.mat.label if self.mat.is_human else self.mat.short
        human = any(f.get("is_human") or [])
        pool = self._category_pool(f["category"], set(values) | {self.mat.label, self.mat.short}, human=human or None)
        tpl = WD_TEMPLATES.get(f["pid"])
        if tpl and len(values) <= 6:
            correct = values[0] if f["pid"] != "P161" else self.rng.choice(values)
            opts = self._mcq(correct, pool)
            if opts:
                q = self._base(f, "mcq", tpl.format(t=t), *opts, f"Wikidata: {f['snippet']}", difficulty=2)
                q["tags"]["template"] = "wd_item"
                out.append(q)
        if pool:
            truthful = self.rng.random() < 0.5
            shown = self.rng.choice(values) if truthful else self.rng.choice(pool)
            stmt = f"«{t}»: {f['label'].lower()} — {shown}."
            q = self._base(f, "truefalse", f"Правда или вымысел? {stmt}", [], truthful,
                           ("Верно. " if truthful else "Неверно. ") + f"Wikidata: {f['snippet']}", difficulty=2)
            q["tags"]["template"] = "tf_wd_item"
            out.append(q)
        return out

    def from_wd_quantity(self, f: dict) -> list[dict]:
        tpl = WD_QTY_TEMPLATES.get(f["pid"])
        if not tpl:
            return []
        raw = f["value_text"]
        variants = self._num_variants(f["amount"], raw.replace(" ", ""))
        variants = [f"{int(float(v.replace(',', '.'))):,}".replace(",", " ") if "," not in v else v for v in variants]
        opts = self._mcq(raw, variants)
        if not opts:
            return []
        t = self.mat.label if self.mat.is_human else self.mat.short
        q = self._base(f, "mcq", tpl.format(t=t), *opts, f"Wikidata: {f['snippet']}", difficulty=3)
        q["tags"]["template"] = "wd_quantity"
        return [q]

    def from_wd_dated_list(self, f: dict) -> list[dict]:
        tpl = WD_LIST_TEMPLATES.get(f["pid"], "Расположите в хронологическом порядке: {t}")
        items, used_years = [], set()
        for it in sorted(f["items"], key=lambda x: x["year"]):
            if it["year"] not in used_years and self.mat.cyr_ok(it["text"]):
                used_years.add(it["year"])
                items.append(it)
        if len(items) < 3:
            return []
        if len(items) > 4:
            idx = sorted(self.rng.sample(range(len(items)), 4))
            items = [items[i] for i in idx]
        return [self._ordering(f, tpl.format(t=self.mat.label if self.mat.is_human else self.mat.short),
                               [(short(i["text"], 120), i["year"]) for i in items], snippet=f["snippet"],
                               template="wd_list")]

    def _ordering(self, f: dict, prompt: str, items: list[tuple[str, int]], snippet: str, template: str,
                  extra_sources: list[int] | None = None, difficulty: int | None = None) -> dict:
        ordered = sorted(items, key=lambda x: x[1])
        ids = [OPTION_IDS[i] for i in range(len(ordered))]
        options = [{"id": ids[i], "text": t, "year": y} for i, (t, y) in enumerate(ordered)]
        answer = list(ids)
        shuffled = options[:]
        for _ in range(10):
            self.rng.shuffle(shuffled)
            if [o["id"] for o in shuffled] != answer:
                break
        years = [y for _, y in ordered]
        gaps = [b - a for a, b in zip(years, years[1:])]
        diff = difficulty or (2 if min(gaps) >= 5 else 3)
        expl = "Правильный порядок: " + "; ".join(f"{t} — {y}" for t, y in ordered)
        q = self._base(f, "ordering", prompt, shuffled, answer, expl, difficulty=diff,
                       extra_sources=extra_sources, snippet=snippet)
        q["tags"]["template"] = template
        return q

    def ordering_from_sentences(self, facts: list[dict], max_questions: int = 4) -> list[dict]:
        singles = [f for f in facts if f["type"] == "year_sentence" and len(f["years"]) == 1]
        out = []
        used: set[str] = set()
        # walk through the article, grouping 4 events with distinct years
        for _ in range(max_questions):
            group, years = [], set()
            for f in singles:
                if f["key"] in used or f["years"][0] in years:
                    continue
                group.append(f)
                years.add(f["years"][0])
                if len(group) == 4:
                    break
            if len(group) < 3:
                break
            used.update(g["key"] for g in group)
            items = [(short(self._mask_years(g["snippet"], g["years"][0], "…"), 150), g["years"][0]) for g in group]
            snippet = "\n".join(g["snippet"] for g in group)
            lead_only = all(g["source_kind"] == "lead" for g in group)
            q = self._ordering(group[0], "Расположите события в хронологическом порядке — от ранних к поздним", items,
                               snippet=snippet, template="order_sentences",
                               extra_sources=[g["source_id"] for g in group[1:]], difficulty=1 if lead_only else None)
            q["tags"]["fact_key"] = "order:" + "|".join(sorted(g["key"] for g in group))
            q["tags"]["covers"] = [g["key"] for g in group]
            out.append(q)
        return out

    def from_image(self, f: dict) -> list[dict]:
        out = []
        same_kind = [x for x in self.facts if x["type"] == "image" and x["is_human"] == f["is_human"] and x["key"] != f["key"]]
        labels = [x["label"] for x in same_kind]
        labels += self._related_labels(human=f["is_human"])
        if f["is_human"]:
            labels += [v for x in self.facts if x["type"] == "wd_item" and x["category"] == "person" for v in x["values"]]
        labels = [l for l in labels if l and len(l) <= 90 and self.mat.cyr_ok(l)]
        hint = "" if f["is_topic"] else f" Подсказка: связь с темой «{self.mat.short}» — {f['relation'].lower()}."
        opts = self._mcq(f["label"], labels)
        if opts:
            prompt = ("Кто на фотографии?" if f["is_human"] else "Что изображено на картинке?") + hint
            q = self._base(f, "image", prompt, *opts, f"Файл Commons связан с «{f['label']}» ({f['relation']}).",
                           image_source_id=f["source_id"], extra_sources=self._wd_source_for(f))
            q["tags"]["template"] = "image_who"
            out.append(q)
        # true/false with the photo
        others = [l for l in labels if normalize(l) != normalize(f["label"])]
        if others:
            truthful = self.rng.random() < 0.5
            shown = f["label"] if truthful else self.rng.choice(others)
            tf = self._base(f, "truefalse", f"Правда или вымысел? На этом изображении — {shown}.", [], truthful,
                            ("Верно. " if truthful else f"Неверно: на изображении {f['label']}. ")
                            + f"Файл Commons связан с «{f['label']}» ({f['relation']}).",
                            image_source_id=f["source_id"], extra_sources=self._wd_source_for(f))
            tf["tags"].update(template="tf_image", fact_key=f"imgtf:{f['key']}")
            out.append(tf)
        # pick the right photo among several
        imgs = [x for x in same_kind if normalize(x["label"]) != normalize(f["label"])]
        if len(imgs) >= 3:
            picked = self.rng.sample(imgs, 3) + [f]
            self.rng.shuffle(picked)
            options = [{"id": OPTION_IDS[i], "text": f"Фото {i + 1}", "image_source_id": x["source_id"]}
                       for i, x in enumerate(picked)]
            answer = options[picked.index(f)]["id"]
            who = "Где на фото" if f["is_human"] else "На какой картинке"
            q = self._base(f, "image", f"{who} «{f['label']}»?{hint}", options, answer,
                           f"Правильное фото — файл Commons, связанный с «{f['label']}».",
                           difficulty=min(3, f["difficulty"] + 1), extra_sources=self._wd_source_for(f))
            q["tags"]["template"] = "image_pick"
            out.append(q)
        return out

    # categories where «another value of the same kind» is reliably wrong for this topic
    ENTITY_SAFE = {"place", "country", "occupation", "genre", "work", "related"}

    def _entity_pool(self, f: dict) -> list[str]:
        """Distractors for a masked name: same category, never a true value of the topic
        (e.g. his other occupations), never something the sentence itself mentions."""
        sent = normalize(f["snippet"])
        if f["is_human"]:
            return [p for p in f["pool"] if normalize(p) != normalize(f["answer"]) and normalize(p) not in sent]
        if f["category"] not in self.ENTITY_SAFE:
            return []  # awards, organisations, positions: a person often has many of them
        true_vals = {v for x in self.facts if x["type"] == "wd_item" for v in x["values"]}
        if f["category"] == "related":
            pool = f["pool"]
        else:
            pool = self._category_pool(f["category"], exclude=true_vals | {f["answer"]})
        true_n = {normalize(v) for v in true_vals}
        article = self._article_text()

        def risky(x: str) -> bool:
            n = normalize(x)
            # anything the article mentions or Wikidata lists for the topic may be true as well
            return n == normalize(f["answer"]) or n in true_n or (len(n) >= 4 and n in article)

        return [p for p in pool if not risky(p)]

    def _article_text(self) -> str:
        if not hasattr(self, "_article_norm"):
            parts = [m.text for m in [self.mat.summary, *self.mat.sections] if m is not None]
            self._article_norm = normalize(" ".join(parts))
        return self._article_norm

    def from_entity_sentence(self, f: dict) -> list[dict]:
        out = []
        pool = self._entity_pool(f)
        who = "Чья фамилия пропущена" if f["is_human"] else "Что пропущено"
        # short articles know few names: 3 honest options are better than a 4th risky one
        opts = self._mcq(f["answer"], pool) or self._mcq(f["answer"], pool, n=3)
        if opts:
            q = self._base(f, "mcq", f"{who}? «{f['masked']}»", *opts, f"В источнике: «{f['snippet']}»")
            q["tags"]["template"] = "cloze_entity"
            out.append(q)
        before = f["masked"].split("____", 1)[0].rstrip()
        prev_word = before.split()[-1] if before.split() else ""
        has_first_name = prev_word[:1].isupper() and prev_word.isalpha()
        # swap only when grammar stays correct and no real first name stays next to a fake surname
        if pool and f["token"] == f["answer"] and not has_first_name:
            truthful = self.rng.random() < 0.5
            shown = f["answer"] if truthful else self.rng.choice(pool)
            stmt = f["masked"].replace("____", shown, 1)
            q = self._base(f, "truefalse", f"Правда или вымысел? «{stmt}»", [], truthful,
                           ("Верно. " if truthful else f"Неверно: в источнике — {f['answer']}. ") + f"«{f['snippet']}»")
            q["tags"]["template"] = "tf_entity"
            out.append(q)
        return out

    def from_related_years(self, f: dict) -> list[dict]:
        items, years = [], set()
        for it in sorted(f["items"], key=lambda x: x["year"]):
            if it["year"] not in years:
                years.add(it["year"])
                items.append(it)
        subsets = [items]
        if len(items) > 4:
            subsets = [[items[i] for i in sorted(self.rng.sample(range(len(items)), 4))]
                       for _ in range(min(3, len(items) - 3))]
        if f["is_human"]:
            prompt = f"Расположите людей, связанных с темой «{self.mat.short}», по году рождения — от старших к младшим"
        else:
            prompt = f"Расположите статьи, связанные с темой «{self.mat.short}», по году (дата из Wikidata) — от ранних к поздним"
        out, seen = [], set()
        for k, sub in enumerate(subsets):
            sig = tuple(i["text"] for i in sub)
            if sig in seen:
                continue
            seen.add(sig)
            q = self._ordering(f, prompt, [(short(i["text"], 120), i["year"]) for i in sub],
                               snippet="\n".join(i["line"] for i in sub), template="related_years",
                               extra_sources=[i["source_id"] for i in sub], difficulty=3)
            q["tags"]["fact_key"] = f"{f['key']}:{k}"
            out.append(q)
        return out

    def _wd_source_for(self, f: dict) -> list[int]:
        if self.mat.wikidata and f.get("relation") not in ("похожая статья", "иллюстрация из статьи", "сама тема"):
            return [self.mat.wikidata.id]
        return []

    # ------------------------------------------------------------------ entry point
    def generate(self) -> list[dict]:
        handlers = {
            "year_sentence": self.from_year_sentence, "number_sentence": self.from_number_sentence,
            "definition": self.from_definition, "description": self.from_description,
            "wd_date": self.from_wd_date, "wd_item": self.from_wd_item, "wd_quantity": self.from_wd_quantity,
            "wd_dated_list": self.from_wd_dated_list, "image": self.from_image,
            "entity_sentence": self.from_entity_sentence, "related_years": self.from_related_years,
        }
        out: list[dict] = []
        for f in self.facts:
            h = handlers.get(f["type"])
            if h:
                out.extend(h(f))
        out.extend(self.ordering_from_sentences(self.facts))
        return out


def generate_candidates(mat: Material, facts: list[dict], seed: int = 0) -> list[dict]:
    return Gen(mat, facts, seed).generate()
