"""Scoring rules per mechanic (pure functions, unit-tested).

points = round(base[mechanic] * difficulty_mult * partial)              — accuracy part
       + round(0.5 * base * difficulty_mult * (1 - t/limit))   if fully correct and in time  — speed bonus
       then * streak multiplier min(1 + 0.1 * (streak - 1), 1.5)   if fully correct

  base: mcq 100, image 100, ordering 150, truefalse 60 (a 50% guess is worth less)
  difficulty_mult: easy 1.0, medium 1.5, hard 2.0
  partial: 1/0 for choice mechanics; for ordering — share of correctly ordered pairs (Kendall)
  skip / time-out: 0 points, streak resets
"""
from itertools import combinations

BASE_POINTS = {"mcq": 100, "image": 100, "truefalse": 60, "ordering": 150}
TIME_LIMITS_S = {"mcq": 20, "image": 20, "truefalse": 15, "ordering": 45}
DIFF_MULT = {1: 1.0, 2: 1.5, 3: 2.0}
STREAK_STEP = 0.1
STREAK_MAX = 1.5


def kendall_partial(correct: list[str], given: list[str]) -> float:
    """Share of item pairs that are in the same relative order as in the correct answer."""
    if not correct or sorted(correct) != sorted(given or []):
        return 0.0
    pos = {x: i for i, x in enumerate(given)}
    pairs = list(combinations(correct, 2))
    if not pairs:
        return 1.0
    ok = sum(1 for a, b in pairs if pos[a] < pos[b])
    return ok / len(pairs)


def check_answer(mechanic: str, answer, response) -> float:
    """Return partial correctness in [0, 1]."""
    if response is None:
        return 0.0
    if mechanic in ("mcq", "image"):
        return 1.0 if str(response) == str(answer) else 0.0
    if mechanic == "truefalse":
        if isinstance(response, str):
            response = response.lower() in ("true", "1", "да", "правда")
        return 1.0 if bool(response) == bool(answer) else 0.0
    if mechanic == "ordering":
        if not isinstance(response, list):
            return 0.0
        return kendall_partial(list(answer), [str(x) for x in response])
    return 0.0


def streak_multiplier(streak: int) -> float:
    """streak = number of consecutive fully correct answers including the current one."""
    if streak <= 1:
        return 1.0
    return min(1.0 + STREAK_STEP * (streak - 1), STREAK_MAX)


def compute_points(mechanic: str, difficulty: int, partial: float, time_ms: int, streak_before: int,
                   skipped: bool = False) -> dict:
    base = BASE_POINTS.get(mechanic, 100)
    mult = DIFF_MULT.get(int(difficulty), 1.5)
    limit_ms = TIME_LIMITS_S.get(mechanic, 20) * 1000
    timed_out = time_ms > limit_ms
    if skipped or timed_out:
        partial = 0.0
    is_correct = partial >= 0.999
    accuracy_pts = round(base * mult * partial)
    time_bonus = 0
    if is_correct:
        time_bonus = round(0.5 * base * mult * max(0.0, 1 - time_ms / limit_ms))
    new_streak = streak_before + 1 if is_correct else 0
    s_mult = streak_multiplier(new_streak) if is_correct else 1.0
    points = round((accuracy_pts + time_bonus) * s_mult)
    return {
        "points": points, "accuracy_points": accuracy_pts, "time_bonus": time_bonus, "streak_mult": s_mult,
        "difficulty_mult": mult, "base": base, "partial": round(partial, 3), "is_correct": is_correct,
        "new_streak": new_streak, "timed_out": timed_out and not skipped, "skipped": skipped,
    }


def max_points(mechanic: str, difficulty: int) -> int:
    """Upper bound without streak (for the result screen 'x of y')."""
    base = BASE_POINTS.get(mechanic, 100)
    return round(base * DIFF_MULT.get(int(difficulty), 1.5) * 1.5)


def grade(accuracy: float) -> tuple[str, str]:
    if accuracy >= 0.9:
        return "Эксперт", "Почти идеально — вы отлично знаете тему!"
    if accuracy >= 0.7:
        return "Знаток", "Сильный результат — осталось несколько пробелов."
    if accuracy >= 0.4:
        return "Любитель", "Неплохо! Загляните в источники — там ответы."
    return "Новичок", "Тема пока новая — источники к каждому вопросу помогут разобраться."
