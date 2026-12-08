"""LLM path with a mocked model response (no key needed): schema mapping + anti-hallucination check."""
import asyncio

from app.generation import llm
from app.generation.facts import Mat, Material
from app.generation.validate import check_content

MAT = Material("Тест", [
    Mat(10, "summary", "Краткое описание", "u", "«Тест» — российский сериал. Премьера состоялась 26 ноября 2026 года."),
    Mat(11, "section", "Производство", "u", "Съёмки прошли в Санкт-Петербурге в 2025 году.", {"index": 1}),
])

FAKE = """{"questions": [
 {"mechanic": "mcq", "difficulty": 1, "prompt": "Когда состоялась премьера сериала «Тест»?",
  "options": ["2024", "2025", "2026", "2027"], "correct_index": 2, "explanation": "",
  "source_id": 10, "support_snippet": "Премьера состоялась 26 ноября 2026 года."},
 {"mechanic": "truefalse", "difficulty": 2, "prompt": "Съёмки прошли в Москве.", "options": [], "correct_bool": false,
  "source_id": 11, "support_snippet": "Съёмки прошли в Санкт-Петербурге в 2025 году."},
 {"mechanic": "mcq", "difficulty": 2, "prompt": "Кто режиссёр сериала?", "options": ["А", "Б", "В", "Г"],
  "correct_index": 0, "source_id": 11, "support_snippet": "Режиссёром выступил Иван Петров."},
 {"mechanic": "ordering", "difficulty": 3, "prompt": "Порядок", "options": ["x", "y", "z"], "correct_order": [0, 0, 1],
  "source_id": 10, "support_snippet": "Премьера состоялась 26 ноября 2026 года."}
]}"""


def test_llm_candidates_are_mapped_and_validated(monkeypatch):
    async def fake_call(prompt: str) -> str:
        assert "[S10]" in prompt and "ДОСЛОВНАЯ" in prompt
        return "```json\n" + FAKE + "\n```"

    monkeypatch.setattr(llm, "call_llm", fake_call)
    cands, errors = asyncio.run(llm.generate_llm_candidates(MAT))
    assert len(cands) == 3 and any("перестановка" in e for e in errors)  # bad ordering dropped at mapping
    results = [check_content(c, MAT.by_id) for c in cands]
    ok = [c for c, (_, errs, _) in zip(cands, results) if not errs]
    bad = [errs for _, errs, _ in results if errs]
    assert len(ok) == 2 and all(c["tags"]["origin"] == "llm" for c in ok)
    assert any("цитата не найдена" in e for e in bad[0])  # invented quote is rejected
    assert ok[0]["answer"] == "c" and ok[1]["answer"] is False


def test_llm_without_key_gives_clear_error():
    try:
        asyncio.run(llm.call_llm("x"))
    except llm.SourceError as e:
        assert "GEMINI_API_KEY" in e.message
    else:
        raise AssertionError("expected SourceError")
