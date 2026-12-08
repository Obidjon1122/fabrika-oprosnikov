"""The five quizzes generated for every topic and how candidates are distributed among them.

The quizzes differ by mechanic, by part of the material (subtopic) and by difficulty. A fact used in
one quiz is not reused in another (fact keys), so the five quizzes really are different.
Adaptation weights act here: mechanic weights scale pool sizes (and the mechanic mix of 'Expert'),
source weights rank candidates.
"""
import random
from collections import Counter

from ..adaptation import INITIAL_RATING, MECH_LABELS, SRC_LABELS
from ..popularity import clamp

QUIZ_SPECS = [
    {"slot": 1, "kind": "basics", "title": "Главное о теме", "mechanic": "mcq", "difficulty": "easy", "pool": 8,
     "per_play": 5, "description": "Ключевые факты из вступления статьи и Wikidata. Механика: выбор одного ответа из четырёх."},
    {"slot": 2, "kind": "picture", "title": "Угадай по картинке", "mechanic": "image", "difficulty": "medium", "pool": 7,
     "per_play": 5, "description": "Свободные фотографии Wikimedia Commons: кто или что изображено, на каком фото нужный объект."},
    {"slot": 3, "kind": "truefalse", "title": "Правда или вымысел", "mechanic": "truefalse", "difficulty": "medium",
     "pool": 10, "per_play": 6, "description": "Утверждения из статьи и Wikidata: часть из них с подменённой датой, числом или фактом."},
    {"slot": 4, "kind": "timeline", "title": "Хронология", "mechanic": "ordering", "difficulty": "hard", "pool": 5,
     "per_play": 3, "description": "Расставьте события по порядку — от ранних к поздним. Частичные баллы за почти верный порядок."},
    {"slot": 5, "kind": "expert", "title": "Эксперт", "mechanic": "mixed", "difficulty": "hard", "pool": 10,
     "per_play": 6, "description": "Смешанные механики по деталям из глубоких разделов статьи. Для тех, кто прошёл остальные."},
]
SPEC_BY_KIND = {s["kind"]: s for s in QUIZ_SPECS}
ASSIGN_ORDER = ["picture", "timeline", "basics", "truefalse", "expert"]
DIFF_FIT = {
    "basics": {1: 1.0, 2: 0.75, 3: 0.3},
    "picture": {1: 1.0, 2: 1.0, 3: 0.8},
    "truefalse": {1: 0.85, 2: 1.0, 3: 0.85},
    "timeline": {1: 0.9, 2: 1.0, 3: 1.0},
    "expert": {1: 0.25, 2: 0.7, 3: 1.0},
}
MIN_QUESTIONS = 3


def _accepts(kind: str, c: dict, relaxed: bool) -> bool:
    m, sk = c["mechanic"], c["tags"].get("source_kind")
    if kind == "picture":
        return m == "image"
    if kind == "timeline":
        return m == "ordering"
    if kind == "basics":
        return m == "mcq" and (sk in ("lead", "wikidata") or (relaxed and c["difficulty"] <= 2))
    if kind == "truefalse":
        return m == "truefalse"
    return True


def _rank(kind: str, c: dict, params: dict, rng: random.Random, generator: str) -> float:
    sk = c["tags"].get("source_kind", "section")
    origin_factor = 0.5 if generator == "llm" and c["tags"].get("origin") == "rule" and c["mechanic"] != "image" else 1.0
    return (params.get(f"generation.src.{sk}", 1.0) * DIFF_FIT[kind].get(c["difficulty"], 0.5)
            * origin_factor * (0.85 + 0.3 * rng.random()))


def _select(kind: str, eligible: list[dict], n: int, params: dict, rng: random.Random, generator: str) -> list[dict]:
    ranked = sorted(eligible, key=lambda c: -_rank(kind, c, params, rng, generator))
    chosen: list[dict] = []
    keys: set[str] = set()

    def ok(c: dict) -> bool:  # one fact -> at most one question per quiz
        return c not in chosen and c["tags"]["fact_key"] not in keys and not set(c["tags"].get("covers", [])) & keys

    def add(c: dict) -> None:
        chosen.append(c)
        keys.add(c["tags"]["fact_key"])
        keys.update(c["tags"].get("covers", []))

    # guarantee a spread of difficulty levels (needed for adaptive question choice)
    for level in (1, 2, 3):
        best = next((c for c in ranked if c["difficulty"] == level and ok(c)), None)
        if best and len(chosen) < n:
            add(best)
    for c in ranked:
        if len(chosen) >= n:
            break
        if ok(c):
            add(c)
    return chosen


def assemble(cands: list[dict], params: dict, seed: int, generator: str = "rule") -> tuple[dict[str, list[dict]], list[str]]:
    rng = random.Random(seed)
    used: set[str] = set()
    result: dict[str, list[dict]] = {}
    log: list[str] = []

    for m, label in MECH_LABELS.items():
        w = params.get(f"generation.mech.{m}", 1.0)
        if abs(w - 1.0) > 1e-6:
            spec = next((s for s in QUIZ_SPECS if s["mechanic"] == m), None)
            if spec:
                n = max(MIN_QUESTIONS, round(spec["pool"] * clamp(w, 0.5, 1.5)))
                log.append(f"Механика «{label}»: вес {w:.2f} → пул «{spec['title']}» {n} вопр. вместо {spec['pool']}")
    for s, label in SRC_LABELS.items():
        w = params.get(f"generation.src.{s}", 1.0)
        if abs(w - 1.0) > 1e-6:
            log.append(f"Источник «{label}»: вес {w:.2f} → такие вопросы {'выше' if w > 1 else 'ниже'} в ранжировании")

    def free(c: dict) -> bool:
        keys = [c["tags"]["fact_key"], *c["tags"].get("covers", [])]
        return not any(k in used for k in keys)

    def take(chosen: list[dict]) -> None:
        for c in chosen:
            used.add(c["tags"]["fact_key"])
            used.update(c["tags"].get("covers", []))

    for kind in ASSIGN_ORDER:
        spec = SPEC_BY_KIND[kind]
        if kind == "expert":
            weights = {m: params.get(f"generation.mech.{m}", 1.0) for m in MECH_LABELS}
            total_w = sum(weights.values()) or 1.0
            chosen: list[dict] = []
            for m in MECH_LABELS:
                n_m = round(spec["pool"] * weights[m] / total_w)
                elig = [c for c in cands if c["mechanic"] == m and free(c) and c not in chosen]
                sel = _select(kind, elig, n_m, params, rng, generator)
                take(sel)  # facts used by one mechanic are not reused by another one
                chosen += sel
            if len(chosen) < spec["pool"]:  # fill the gap with whatever is left
                rest = [c for c in cands if free(c) and c not in chosen]
                chosen += _select(kind, rest, spec["pool"] - len(chosen), params, rng, generator)
            mix = Counter(c["mechanic"] for c in chosen)
            log.append("«Эксперт»: состав по весам механик — " + ", ".join(f"{MECH_LABELS[m]} {mix.get(m, 0)}" for m in MECH_LABELS))
        else:
            w = params.get(f"generation.mech.{spec['mechanic']}", 1.0)
            n = max(MIN_QUESTIONS, round(spec["pool"] * clamp(w, 0.5, 1.5)))
            elig = [c for c in cands if _accepts(kind, c, False) and free(c)]
            if len(elig) < n:
                elig += [c for c in cands if _accepts(kind, c, True) and free(c) and c not in elig]
            chosen = _select(kind, elig, n, params, rng, generator)
        rng.shuffle(chosen)
        chosen.sort(key=lambda c: c["difficulty"])
        take(chosen)
        result[kind] = chosen
    return result, log


def subtopic_for(kind: str, chosen: list[dict]) -> str:
    if kind == "picture":
        return f"Медиа: {len(chosen)} изображений Wikimedia Commons"
    secs = Counter(c["tags"].get("section") or "" for c in chosen)
    names = [s for s, _ in secs.most_common(3) if s]
    return "; ".join(names)


def initial_rating(difficulty: int) -> float:
    return INITIAL_RATING.get(int(difficulty), 1000.0)
