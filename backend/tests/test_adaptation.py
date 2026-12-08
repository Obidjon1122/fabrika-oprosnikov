import random

from app import adaptation
from app.models import AdaptationEvent, Player, Question, Quiz, Topic


def test_expected_and_elo_symmetry():
    assert abs(adaptation.expected(1000, 1000) - 0.5) < 1e-9
    up = adaptation.elo_update(1000, 1000, 1.0, 10_000, 20_000, 32, 16)
    assert up["player_after"] == 1016 and up["question_after"] == 992
    down = adaptation.elo_update(1000, 1000, 0.0, 10_000, 20_000, 32, 16)
    assert down["player_after"] == 984 and down["question_after"] == 1008


def test_time_factor_and_clamp():
    fast = adaptation.elo_update(1000, 1000, 1.0, 1000, 20_000, 32, 16)
    assert fast["time_factor"] == 1.25 and fast["player_after"] == 1020
    slow = adaptation.elo_update(1000, 1000, 0.0, 19_000, 20_000, 32, 16)
    assert slow["time_factor"] == 0.75 and slow["player_after"] == 988
    low = adaptation.elo_update(600, 1600, 0.0, 10_000, 20_000, 32, 16)
    assert low["player_after"] >= adaptation.RATING_MIN


def test_level_of():
    assert adaptation.level_of(850) == 1 and adaptation.level_of(1000) == 2 and adaptation.level_of(1200) == 3


def _q(i, rating, weight=1.0):
    q = Question(id=i, mechanic="mcq", prompt="p", answer="a", rating=rating, weight=weight, enabled=True)
    return q


def test_pick_next_follows_player_rating():
    qs = [_q(1, 850), _q(2, 1000), _q(3, 1150)]
    params = {"player.target_offset": 50.0}
    weak, _ = adaptation.pick_next(qs, 800, params, set(), random.Random(1))
    strong, reason = adaptation.pick_next(qs, 1150, params, set(), random.Random(1))
    assert weak.id == 1 and strong.id == 3
    assert "рейтинг" in reason
    # already asked questions are excluded
    nxt, _ = adaptation.pick_next(qs, 1150, params, {3}, random.Random(1))
    assert nxt.id == 2


def test_edited_question_goes_first_until_seen():
    qs = [_q(1, 1000), _q(2, 1500), _q(3, 1010)]
    qs[1].version = 2  # changed by the editor, far from the player's level
    params = {"player.target_offset": 50.0}
    q, reason = adaptation.pick_next(qs, 1000, params, set(), random.Random(1), priority={2})
    assert q.id == 2 and "исправлен редактором" in reason
    # once answered (or with no priority) the usual rating rule applies
    q, _ = adaptation.pick_next(qs, 1000, params, {2}, random.Random(1), priority={2})
    assert q.id in (1, 3)


def test_low_weight_question_is_avoided():
    qs = [_q(1, 1040, weight=0.1), _q(2, 1100, weight=1.0)]
    q, _ = adaptation.pick_next(qs, 1000, {"player.target_offset": 50.0}, set(), random.Random(2))
    assert q.id == 2


def _make_question(db, mechanic="truefalse", kind="section"):
    t = Topic(lang="ru", title=f"T{random.random()}", page_url="x")
    db.add(t)
    db.flush()
    z = Quiz(topic_id=t.id, kind="truefalse", title="z", mechanic=mechanic)
    db.add(z)
    db.flush()
    q = Question(quiz_id=z.id, mechanic=mechanic, prompt="p", answer=True, rating=1000, weight=1.0,
                 tags={"source_kind": kind, "initial_weight": 1.0}, base_difficulty=2)
    db.add(q)
    db.commit()
    return q


def test_editor_vote_changes_generation_weights_and_logs(db):
    adaptation.reset(db, "all")
    q = _make_question(db)
    before = adaptation.get_params(db)
    changes = adaptation.editor_vote(db, q, "down")
    db.commit()
    after = adaptation.get_params(db)
    assert after["generation.mech.truefalse"] == before["generation.mech.truefalse"] - 0.10
    assert after["generation.src.section"] == before["generation.src.section"] - 0.05
    assert q.weight == 0.6 and q.thumbs_down == 1
    assert {c["target"] for c in changes} >= {"generation.mech.truefalse", "generation.src.section"}
    ev = db.query(AdaptationEvent).filter(AdaptationEvent.signal == "editor_vote").all()
    assert len(ev) >= 3 and all(e.reason for e in ev)


def test_param_bounds(db):
    adaptation.reset(db, "all")
    q = _make_question(db, mechanic="ordering")
    for _ in range(30):
        adaptation.editor_vote(db, q, "down")
    db.commit()
    assert adaptation.get_params(db)["generation.mech.ordering"] == adaptation.DEFS_BY_KEY["generation.mech.ordering"]["min"]


def test_answer_updates_player_and_question_and_reset(db):
    adaptation.reset(db, "all")
    params = adaptation.get_params(db)
    p = Player(id="p-test", name="T", rating=1000)
    db.add(p)
    q = _make_question(db, mechanic="mcq")
    upd = adaptation.apply_answer(db, p, q, 1.0, 5000, 20_000, False, params)
    db.commit()
    assert p.rating > 1000 and q.rating < 1000 and q.attempts == 1 and upd["applied"]
    preview = adaptation.apply_answer(db, p, q, 1.0, 5000, 20_000, False, params, preview=True)
    assert not preview["applied"] and q.attempts == 1
    adaptation.reset(db, "players")
    assert db.get(Player, "p-test").rating == 1000
    adaptation.reset(db, "questions")
    assert q.rating == adaptation.INITIAL_RATING[2]


def test_topic_signal_moves_weights_towards_picked_topic(db):
    adaptation.reset(db, "all")
    db.query(Topic).update({Topic.is_current: False})
    a = Topic(lang="ru", title="Rising", page_url="x", is_current=True, components={"views": 0.1, "growth": 1.0, "trends": 0})
    b = Topic(lang="ru", title="Big", page_url="x", is_current=True, components={"views": 1.0, "growth": 0.0, "trends": 0})
    db.add_all([a, b])
    db.commit()
    w0 = adaptation.get_params(db)
    adaptation.topic_signal(db, a, +1)
    db.commit()
    w1 = adaptation.get_params(db)
    assert w1["popularity.w_growth"] > w0["popularity.w_growth"]
    assert w1["popularity.w_views"] < w0["popularity.w_views"]
    assert abs(sum(w1[f"popularity.w_{f}"] for f in ("views", "growth", "trends")) - 1.0) < 1e-3
    adaptation.reset(db, "popularity")
    assert adaptation.get_params(db)["popularity.w_growth"] == 0.30
