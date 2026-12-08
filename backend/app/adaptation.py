"""Adaptation: weights and ratings that change from editor and player actions.

Signals -> parameters (all persisted in SQLite, every change is logged in adaptation_events):

1. Player answers (correctness + time) -> Elo-like player rating and question rating.
     E = 1 / (1 + 10^((R_q - R_p)/400))          expected success
     R_p += K_p * f_time * (S - E)               S = 1 / 0 / partial (ordering), f_time = 1.25 fast-correct, 0.75 slow
     R_q -= K_q * (S - E)
   The next question = the unanswered one whose rating is closest to R_p + target_offset, divided by its weight.
   Question rating -> displayed difficulty (<925 easy, <1075 medium, otherwise hard) and score multiplier.
2. Player skips -> question weight * 0.95 (asked less often).
3. Editor thumbs up/down on a question -> question weight (*1.15 / *0.6), generation weight of its mechanic
   (+0.05 / -0.10) and of its source kind (+0.03 / -0.05). Mechanic weights scale quiz pool sizes and the
   mechanic mix of the 'Expert' quiz; source weights rank candidates during generation.
4. Editor edits a generated question -> mechanic weight -0.03, source weight -0.02 (generator made a mistake).
5. Editor picks a topic for generation / dismisses a topic -> popularity factor weights move towards /
   away from that topic's factor profile: w_f += lr * sign * (C_f(topic) - mean C_f), clamped, renormalised.
"""
import random
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import AdaptationEvent, AdaptationParam, Player, Question, Topic
from .popularity import FACTOR_LABELS, FACTORS

MECH_LABELS = {"mcq": "Выбор ответа", "image": "Угадай по картинке", "truefalse": "Правда или вымысел", "ordering": "Хронология"}
SRC_LABELS = {"lead": "Вступление и аннотация", "section": "Разделы статьи", "wikidata": "Wikidata", "media": "Изображения Commons"}
LEVEL_LABELS = {1: "лёгкий", 2: "средний", 3: "сложный"}
INITIAL_RATING = {1: 850.0, 2: 1000.0, 3: 1150.0}
RATING_MIN, RATING_MAX = 600.0, 1600.0

PARAM_DEFS: list[dict] = [
    *[{"key": f"popularity.w_{f}", "group": "popularity", "label": f"Вес: {FACTOR_LABELS[f]}",
       "description": "Вес фактора в формуле популярности; меняется, когда редактор выбирает или отклоняет темы.",
       "default": d, "min": 0.05, "max": 0.9, "adaptive": True} for f, d in zip(FACTORS, (0.55, 0.30, 0.15))],
    {"key": "popularity.lr", "group": "rules", "label": "Скорость подстройки весов популярности",
     "description": "Насколько сильно один выбор редактора сдвигает веса.", "default": 0.05, "min": 0.0, "max": 0.3, "adaptive": False},
    *[{"key": f"generation.mech.{m}", "group": "mechanics", "label": f"Механика: {lbl}",
       "description": "Множитель размера пула вопросов и доли механики в «Эксперте»; меняется от оценок и правок редактора.",
       "default": 1.0, "min": 0.3, "max": 2.0, "adaptive": True} for m, lbl in MECH_LABELS.items()],
    *[{"key": f"generation.src.{s}", "group": "sources", "label": f"Источник: {lbl}",
       "description": "Приоритет вопросов из этого типа материалов при генерации; меняется от оценок и правок редактора.",
       "default": 1.0, "min": 0.3, "max": 2.0, "adaptive": True} for s, lbl in SRC_LABELS.items()],
    {"key": "player.k", "group": "rules", "label": "K-фактор игрока (Эло)", "description": "Шаг изменения рейтинга игрока.",
     "default": 32.0, "min": 4.0, "max": 64.0, "adaptive": False},
    {"key": "question.k", "group": "rules", "label": "K-фактор вопроса (Эло)", "description": "Шаг изменения рейтинга вопроса.",
     "default": 16.0, "min": 0.0, "max": 64.0, "adaptive": False},
    {"key": "player.target_offset", "group": "rules", "label": "Целевой запас сложности",
     "description": "Следующий вопрос ищется около «рейтинг игрока + запас» (≈57% шанс ответить верно при 50).",
     "default": 50.0, "min": -200.0, "max": 300.0, "adaptive": False},
    {"key": "player.default_rating", "group": "rules", "label": "Стартовый рейтинг игрока", "description": "",
     "default": 1000.0, "min": 600.0, "max": 1600.0, "adaptive": False},
]
DEFS_BY_KEY = {d["key"]: d for d in PARAM_DEFS}


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- params storage
def ensure_params(db: Session) -> None:
    existing = set(db.scalars(select(AdaptationParam.key)))
    for d in PARAM_DEFS:
        if d["key"] not in existing:
            db.add(AdaptationParam(key=d["key"], group=d["group"], label=d["label"], description=d["description"],
                                   value=d["default"], default=d["default"], min_value=d["min"], max_value=d["max"],
                                   adaptive=d["adaptive"]))
    db.commit()


def get_params(db: Session) -> dict[str, float]:
    vals = {p.key: p.value for p in db.scalars(select(AdaptationParam))}
    return {d["key"]: vals.get(d["key"], d["default"]) for d in PARAM_DEFS}


def log_event(db: Session, signal: str, actor: str, target: str, target_label: str, old: float | None,
              new: float | None, reason: str, context: dict | None = None) -> AdaptationEvent:
    ev = AdaptationEvent(signal=signal, actor=actor, target=target, target_label=target_label, old_value=old,
                         new_value=new, reason=reason, context=context or {})
    db.add(ev)
    return ev


def shift_param(db: Session, key: str, delta: float, signal: str, actor: str, reason: str,
                context: dict | None = None) -> tuple[float, float]:
    p = db.get(AdaptationParam, key)
    if p is None:
        ensure_params(db)
        p = db.get(AdaptationParam, key)
    old = p.value
    new = round(clamp(old + delta, p.min_value, p.max_value), 4)
    if abs(new - old) > 1e-9:
        p.value = new
        log_event(db, signal, actor, key, p.label, old, new, reason, context)
    return old, new


# ---------------------------------------------------------------- Elo
def level_of(rating: float) -> int:
    return 1 if rating < 925 else (2 if rating < 1075 else 3)


def expected(r_player: float, r_question: float) -> float:
    return 1.0 / (1.0 + 10 ** ((r_question - r_player) / 400.0))


def elo_update(r_player: float, r_question: float, partial: float, time_ms: int, limit_ms: int,
               k_player: float, k_question: float, skipped: bool = False) -> dict:
    e = expected(r_player, r_question)
    s = 0.0 if skipped else partial
    time_factor, time_note = 1.0, ""
    if not skipped and partial >= 0.999 and time_ms < 0.35 * limit_ms:
        time_factor, time_note = 1.25, "быстрый верный ответ ×1.25"
    elif not skipped and time_ms > 0.8 * limit_ms:
        time_factor, time_note = 0.75, "медленный ответ ×0.75"
    rp = clamp(r_player + k_player * time_factor * (s - e), RATING_MIN, RATING_MAX)
    rq = clamp(r_question - k_question * (s - e), RATING_MIN, RATING_MAX)
    return {"expected": round(e, 3), "score": s, "time_factor": time_factor, "time_note": time_note,
            "player_before": r_player, "player_after": round(rp, 1),
            "question_before": r_question, "question_after": round(rq, 1)}


def pick_next(questions: list[Question], player_rating: float, params: dict, asked: set[int],
              rng: random.Random | None = None, priority: set[int] | None = None) -> tuple[Question | None, str]:
    """Next question: rating closest to player + offset, divided by the question weight.
    `priority` — questions changed by the editor that this player has not seen in their current
    version: they go first, so an edit is visible in the very next playthrough."""
    rng = rng or random.Random()
    pool = [q for q in questions if q.enabled and q.id not in asked]
    if not pool:
        return None, ""
    target = player_rating + params.get("player.target_offset", 50.0)

    def cost(q: Question) -> float:
        return abs(q.rating - target) / max(q.weight, 0.1) + rng.uniform(0, 12)

    fresh = [q for q in pool if priority and q.id in priority]
    best = min(fresh or pool, key=cost)
    lvl = LEVEL_LABELS[level_of(best.rating)]
    if fresh:
        return best, (f"Вопрос исправлен редактором (версия {best.version}), а вы ещё не видели новую версию — "
                      f"показываем его в первую очередь. Это {lvl} вопрос (рейтинг {best.rating:.0f}).")
    reason = (f"Ваш рейтинг {player_rating:.0f} → ищем вопрос около {target:.0f}. "
              f"Выбран {lvl} вопрос (рейтинг {best.rating:.0f}, вес {best.weight:.2f}) из {len(pool)} оставшихся.")
    return best, reason


def initial_question_weight(params: dict, mechanic: str, source_kind: str) -> float:
    return round(params.get(f"generation.mech.{mechanic}", 1.0) * params.get(f"generation.src.{source_kind}", 1.0), 3)


# ---------------------------------------------------------------- signals
def apply_answer(db: Session, player: Player, q: Question, partial: float, time_ms: int, limit_ms: int,
                 skipped: bool, params: dict, preview: bool = False) -> dict:
    """Update ratings/stats after an answer. Preview plays (editor) do not change adaptation."""
    upd = elo_update(player.rating, q.rating, partial, time_ms, limit_ms, params["player.k"], params["question.k"], skipped)
    if preview:
        upd["applied"] = False
        return upd
    upd["applied"] = True
    old_level = level_of(q.rating)
    q.attempts += 1
    q.correct_sum += 0.0 if skipped else partial
    q.total_time_ms += int(time_ms)
    actor = f"player:{player.id[:8]}"
    ctx = {"question_id": q.id, "partial": round(partial, 3), "time_ms": int(time_ms), "skipped": skipped,
           "expected": upd["expected"]}
    verdict = "пропуск" if skipped else ("верно" if partial >= 0.999 else ("частично" if partial > 0 else "неверно"))
    log_event(db, "skip" if skipped else "answer", actor, f"player:{player.id}", f"Рейтинг игрока «{player.name}»",
              player.rating, upd["player_after"],
              f"Вопрос #{q.id}: {verdict} за {time_ms / 1000:.1f} с при ожидаемом успехе {upd['expected']:.0%}"
              + (f"; {upd['time_note']}" if upd["time_note"] else ""), ctx)
    player.rating = upd["player_after"]
    player.answers += 1
    q.rating = upd["question_after"]
    new_level = level_of(q.rating)
    if new_level != old_level:
        log_event(db, "answer", actor, f"question:{q.id}", f"Сложность вопроса #{q.id}", upd["question_before"], q.rating,
                  f"Ответы игроков изменили сложность: {LEVEL_LABELS[old_level]} → {LEVEL_LABELS[new_level]} "
                  f"(точность {q.correct_sum / max(q.attempts, 1):.0%} за {q.attempts} попыт.)", ctx)
    if skipped:
        old_w = q.weight
        q.weight = round(clamp(q.weight * 0.95, 0.1, 3.0), 3)
        log_event(db, "skip", actor, f"question:{q.id}", f"Вес вопроса #{q.id}", old_w, q.weight,
                  "Игрок пропустил вопрос → вопрос будет выпадать реже", ctx)
    return upd


def editor_vote(db: Session, q: Question, vote: str) -> list[dict]:
    up = vote == "up"
    kind = (q.tags or {}).get("source_kind", "section")
    changes = []
    old_w = q.weight
    q.weight = round(clamp(q.weight * (1.15 if up else 0.6), 0.1, 3.0), 3)
    if up:
        q.thumbs_up += 1
    else:
        q.thumbs_down += 1
    why = "Редактор: 👍 вопрос #%d" % q.id if up else "Редактор: 👎 вопрос #%d" % q.id
    log_event(db, "editor_vote", "editor", f"question:{q.id}", f"Вес вопроса #{q.id}", old_w, q.weight,
              why + (" → чаще в игре" if up else " → реже в игре"), {"question_id": q.id, "vote": vote})
    changes.append({"target": f"question:{q.id}", "old": old_w, "new": q.weight})
    mech_key = f"generation.mech.{q.mechanic}"
    o, n = shift_param(db, mech_key, 0.05 if up else -0.10, "editor_vote", "editor",
                       f"{why} ({MECH_LABELS.get(q.mechanic, q.mechanic)}) → в новых генерациях "
                       + ("больше" if up else "меньше") + " вопросов этой механики", {"question_id": q.id, "vote": vote})
    changes.append({"target": mech_key, "old": o, "new": n})
    src_key = f"generation.src.{kind}"
    if src_key in DEFS_BY_KEY:
        o, n = shift_param(db, src_key, 0.03 if up else -0.05, "editor_vote", "editor",
                           f"{why} (источник: {SRC_LABELS.get(kind, kind)}) → такие факты "
                           + ("приоритетнее" if up else "реже") + " при генерации", {"question_id": q.id, "vote": vote})
        changes.append({"target": src_key, "old": o, "new": n})
    return changes


def editor_edit(db: Session, q: Question) -> list[dict]:
    """First edit of a generated question = the generator made a mistake of this kind."""
    if q.edits > 1 or q.origin == "editor":
        return []
    kind = (q.tags or {}).get("source_kind", "section")
    reason = f"Редактор исправил сгенерированный вопрос #{q.id} → генератор менее уверен в"
    out = []
    o, n = shift_param(db, f"generation.mech.{q.mechanic}", -0.03, "editor_edit", "editor",
                       f"{reason} механике «{MECH_LABELS.get(q.mechanic, q.mechanic)}»", {"question_id": q.id})
    out.append({"target": f"generation.mech.{q.mechanic}", "old": o, "new": n})
    if f"generation.src.{kind}" in DEFS_BY_KEY:
        o, n = shift_param(db, f"generation.src.{kind}", -0.02, "editor_edit", "editor",
                           f"{reason} источнике «{SRC_LABELS.get(kind, kind)}»", {"question_id": q.id})
        out.append({"target": f"generation.src.{kind}", "old": o, "new": n})
    return out


def topic_signal(db: Session, topic: Topic, sign: int) -> list[dict]:
    """sign=+1: editor generated quizzes for the topic; -1: editor dismissed it."""
    params = get_params(db)
    lr = params["popularity.lr"]
    current = list(db.scalars(select(Topic).where(Topic.is_current.is_(True), Topic.hidden.is_(False))))
    if not current or lr <= 0:
        return []
    means = {f: sum(float((t.components or {}).get(f, 0)) for t in current) / len(current) for f in FACTORS}
    raw = {}
    for f in FACTORS:
        c = float((topic.components or {}).get(f, 0))
        raw[f] = clamp(params[f"popularity.w_{f}"] + lr * sign * (c - means[f]), 0.05, 0.9)
    s = sum(raw.values())
    action = "выбрал для генерации" if sign > 0 else "отклонил"
    changes = []
    for f in FACTORS:
        key = f"popularity.w_{f}"
        new = round(raw[f] / s, 4)
        old = params[key]
        c = float((topic.components or {}).get(f, 0))
        reason = (f"Редактор {action} тему «{topic.title}»: фактор «{FACTOR_LABELS[f]}» у неё {c:.2f} "
                  f"(среднее {means[f]:.2f})")
        o, n = shift_param(db, key, new - old, "topic_pick" if sign > 0 else "topic_dismiss", "editor", reason,
                           {"topic_id": topic.id, "component": c, "mean": round(means[f], 3)})
        changes.append({"target": key, "old": o, "new": n})
    return changes


RESET_SCOPES = {
    "all": "всё",
    "popularity": "веса популярности",
    "generation": "веса генерации (механики и источники)",
    "players": "рейтинги игроков",
    "questions": "рейтинги и веса вопросов",
}


def reset(db: Session, scope: str = "all") -> dict:
    if scope not in RESET_SCOPES:
        raise ValueError(f"unknown scope {scope}")
    counts = {"params": 0, "players": 0, "questions": 0}
    groups = {"popularity": ["popularity"], "generation": ["mechanics", "sources"], "all": ["popularity", "mechanics", "sources"]}
    for p in db.scalars(select(AdaptationParam)):
        if p.group in groups.get(scope, []) and p.value != p.default:
            p.value = p.default
            counts["params"] += 1
    if scope in ("all", "players"):
        default_rating = DEFS_BY_KEY["player.default_rating"]["default"]
        for pl in db.scalars(select(Player)):
            if pl.rating != default_rating:
                pl.rating = default_rating
                counts["players"] += 1
    if scope in ("all", "questions"):
        for q in db.scalars(select(Question)):
            init = INITIAL_RATING.get(q.base_difficulty, 1000.0)
            init_w = float((q.tags or {}).get("initial_weight", 1.0))
            if q.rating != init or q.weight != init_w:
                q.rating, q.weight = init, init_w
                counts["questions"] += 1
    log_event(db, "reset", "editor", f"scope:{scope}", f"Сброс: {RESET_SCOPES[scope]}", None, None,
              f"Сброс адаптации ({RESET_SCOPES[scope]}): параметров {counts['params']}, игроков {counts['players']}, "
              f"вопросов {counts['questions']} возвращены к начальным значениям", counts)
    db.commit()
    return counts


def overview(db: Session, limit_events: int = 150) -> dict:
    params = list(db.scalars(select(AdaptationParam)))
    order = {d["key"]: i for i, d in enumerate(PARAM_DEFS)}
    params.sort(key=lambda p: order.get(p.key, 999))
    events = list(db.scalars(select(AdaptationEvent).order_by(AdaptationEvent.id.desc()).limit(limit_events)))
    players = list(db.scalars(select(Player).order_by(Player.answers.desc()).limit(20)))
    moved = list(db.scalars(
        select(Question).where(Question.attempts > 0).order_by(func.abs(Question.rating - 1000).desc()).limit(12)
    ))
    signal_counts = dict(db.execute(select(AdaptationEvent.signal, func.count()).group_by(AdaptationEvent.signal)).all())
    return {
        "params": [{
            "key": p.key, "group": p.group, "label": p.label, "description": p.description, "value": p.value,
            "default": p.default, "min": p.min_value, "max": p.max_value, "adaptive": p.adaptive,
            "changed": abs(p.value - p.default) > 1e-9,
            "updated_at": p.updated_at.isoformat() if isinstance(p.updated_at, datetime) else None,
        } for p in params],
        "events": [{
            "id": e.id, "created_at": e.created_at.isoformat(), "signal": e.signal, "actor": e.actor, "target": e.target,
            "target_label": e.target_label, "old_value": e.old_value, "new_value": e.new_value, "reason": e.reason,
            "context": e.context,
        } for e in events],
        "players": [{"id": p.id, "name": p.name, "rating": p.rating, "level": LEVEL_LABELS[level_of(p.rating)],
                     "answers": p.answers, "games": p.games} for p in players],
        "questions": [{"id": q.id, "quiz_id": q.quiz_id, "prompt": q.prompt[:140], "mechanic": q.mechanic,
                       "base_level": LEVEL_LABELS.get(q.base_difficulty, "?"), "level": LEVEL_LABELS[level_of(q.rating)],
                       "initial_rating": INITIAL_RATING.get(q.base_difficulty, 1000.0), "rating": q.rating,
                       "weight": q.weight, "attempts": q.attempts,
                       "accuracy": round(q.correct_sum / q.attempts, 3) if q.attempts else None} for q in moved],
        "signal_counts": signal_counts,
        "reset_scopes": RESET_SCOPES,
    }
