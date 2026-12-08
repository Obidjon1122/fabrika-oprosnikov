from app import scoring


def test_choice_mechanics():
    assert scoring.check_answer("mcq", "b", "b") == 1.0
    assert scoring.check_answer("mcq", "b", "a") == 0.0
    assert scoring.check_answer("image", "c", "c") == 1.0
    assert scoring.check_answer("truefalse", True, True) == 1.0
    assert scoring.check_answer("truefalse", False, True) == 0.0
    assert scoring.check_answer("truefalse", False, "false") == 1.0
    assert scoring.check_answer("mcq", "a", None) == 0.0


def test_ordering_partial_credit_kendall():
    correct = ["a", "b", "c", "d"]
    assert scoring.check_answer("ordering", correct, ["a", "b", "c", "d"]) == 1.0
    assert scoring.check_answer("ordering", correct, ["d", "c", "b", "a"]) == 0.0
    # one adjacent swap -> 5 of 6 pairs in order
    assert abs(scoring.check_answer("ordering", correct, ["b", "a", "c", "d"]) - 5 / 6) < 1e-9
    # wrong set of items -> 0
    assert scoring.check_answer("ordering", correct, ["a", "b", "c"]) == 0.0


def test_points_difficulty_time_and_streak():
    slow = scoring.compute_points("mcq", 1, 1.0, time_ms=20_000, streak_before=0)
    assert slow["points"] == 100 and slow["time_bonus"] == 0 and slow["new_streak"] == 1
    fast = scoring.compute_points("mcq", 1, 1.0, time_ms=0, streak_before=0)
    assert fast["points"] == 150  # 100 + 50 speed bonus
    hard = scoring.compute_points("mcq", 3, 1.0, time_ms=20_000, streak_before=0)
    assert hard["points"] == 200  # x2 for hard
    streak = scoring.compute_points("mcq", 1, 1.0, time_ms=20_000, streak_before=2)
    assert streak["streak_mult"] == 1.2 and streak["points"] == 120
    capped = scoring.compute_points("mcq", 1, 1.0, time_ms=20_000, streak_before=20)
    assert capped["streak_mult"] == scoring.STREAK_MAX


def test_truefalse_worth_less_and_wrong_resets_streak():
    tf = scoring.compute_points("truefalse", 1, 1.0, time_ms=15_000, streak_before=0)
    assert tf["points"] == 60
    wrong = scoring.compute_points("mcq", 2, 0.0, time_ms=1000, streak_before=5)
    assert wrong["points"] == 0 and wrong["new_streak"] == 0 and not wrong["is_correct"]


def test_ordering_partial_points_no_bonus():
    p = scoring.compute_points("ordering", 2, 0.5, time_ms=1000, streak_before=3)
    assert p["points"] == round(150 * 1.5 * 0.5) and p["time_bonus"] == 0 and p["new_streak"] == 0


def test_skip_and_timeout_score_zero():
    assert scoring.compute_points("mcq", 1, 1.0, 1000, 3, skipped=True)["points"] == 0
    t = scoring.compute_points("mcq", 1, 1.0, 25_000, 3)
    assert t["points"] == 0 and t["timed_out"]


def test_grade():
    assert scoring.grade(0.95)[0] == "Эксперт"
    assert scoring.grade(0.1)[0] == "Новичок"
