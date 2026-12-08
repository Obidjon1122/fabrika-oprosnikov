"""Rule-based generator on REAL materials from the committed snapshot."""
from collections import Counter

import pytest

from app.generation.facts import Mat, Material, extract_facts
from app.generation.rule_based import generate_candidates, option_key
from app.generation.specs import assemble
from app.generation.validate import check_content
from app.services.snapshot import load_snapshot
from app.textutil import display_name, split_sentences

SNAP = load_snapshot()
TITLES = list(SNAP.get("materials", {}).keys())


def material(title: str) -> Material:
    items = SNAP["materials"][title]
    return Material(title, [Mat(i + 1, it["kind"], it["title"], it["url"], it["text"], it["meta"]) for i, it in enumerate(items)])


@pytest.mark.parametrize("title", TITLES)
def test_every_candidate_is_valid_and_traceable(title):
    mat = material(title)
    facts = extract_facts(mat)
    cands = generate_candidates(mat, facts, seed=1)
    assert len(cands) >= 10
    for c in cands:
        _, errors, _ = check_content(c, mat.by_id)
        assert errors == [], (c["prompt"], errors)
        assert c["source_ids"] and c["support_snippet"]
        assert c["tags"]["fact_key"]


@pytest.mark.parametrize("title", TITLES)
def test_options_are_distinct_people(title):
    mat = material(title)
    for c in generate_candidates(mat, extract_facts(mat), seed=3):
        if c["mechanic"] in ("mcq", "image") and not any(o.get("image_source_id") for o in c["options"]):
            keys = [option_key(o["text"]) for o in c["options"]]
            assert len(keys) == len(set(keys)), c["options"]


@pytest.mark.parametrize("title", TITLES)
def test_entity_cloze_has_a_single_correct_answer(title):
    """Distractors of «what is missing» must be wrong: not mentioned in the sentence itself and not
    another true Wikidata value of the topic (e.g. the actor's other occupations)."""
    from app.textutil import normalize

    mat = material(title)
    facts = extract_facts(mat)
    true_vals = {normalize(v) for f in facts if f["type"] == "wd_item" for v in f["values"]}
    for c in generate_candidates(mat, facts, seed=2):
        if c["tags"].get("template") != "cloze_entity":
            continue
        sent = normalize(c["support_snippet"])
        for o in c["options"]:
            if o["id"] == c["answer"]:
                continue
            n = normalize(o["text"])
            assert n not in sent, (c["prompt"], o["text"])
            assert n not in true_vals, (c["prompt"], o["text"])


def test_five_quizzes_differ_and_use_both_mechanics():
    mat = material(TITLES[0])
    cands = generate_candidates(mat, extract_facts(mat), seed=1)
    params = {"generation.mech.mcq": 1.0, "generation.mech.image": 1.0, "generation.mech.truefalse": 1.0,
              "generation.mech.ordering": 1.0}
    groups, _ = assemble(cands, params, seed=1)
    assert set(groups) == {"basics", "picture", "truefalse", "timeline", "expert"}
    keys = [c["tags"]["fact_key"] for g in groups.values() for c in g]
    assert len(keys) == len(set(keys)), "a fact is reused in two quizzes"
    assert all(c["mechanic"] == "image" for c in groups["picture"])
    assert all(c["mechanic"] == "ordering" for c in groups["timeline"])
    assert all(c["mechanic"] == "truefalse" for c in groups["truefalse"])
    # pools have a spread of difficulty levels for adaptive selection
    assert len({c["difficulty"] for c in groups["expert"]}) >= 2


def test_mechanic_weight_changes_pool_size():
    mat = material(TITLES[0])
    cands = generate_candidates(mat, extract_facts(mat), seed=1)
    base = {f"generation.mech.{m}": 1.0 for m in ("mcq", "image", "truefalse", "ordering")}
    g1, _ = assemble(cands, base, seed=1)
    g2, log = assemble(cands, {**base, "generation.mech.truefalse": 0.6}, seed=1)
    assert len(g2["truefalse"]) < len(g1["truefalse"])
    assert any("Правда или вымысел" in line for line in log)
    mix1, mix2 = Counter(c["mechanic"] for c in g1["expert"]), Counter(c["mechanic"] for c in g2["expert"])
    assert mix2["truefalse"] <= mix1["truefalse"]


def test_sentence_splitter_and_names():
    s = split_sentences("И. В. Сталин родился в 1878 г. в Гори. Основные фильмы: «Сойка-пересмешница. Часть 1» (2014). Конец.")
    assert s[0].startswith("И. В. Сталин") and "Гори" in s[0]
    assert any("Часть 1" in x and "Сойка" in x for x in s)
    assert display_name("Сталин, Иосиф Виссарионович") == "Иосиф Виссарионович Сталин"
    assert display_name("Сталин (сериал)") == "Сталин"
