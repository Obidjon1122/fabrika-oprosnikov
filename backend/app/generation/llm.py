"""Optional LLM generator (Google Gemini free tier or Groq). Structured JSON output, validated by the
same rules as the rule-based generator: every question must cite a source id and a verbatim snippet.

The LLM never sees or produces images — 'guess by picture' questions always come from Commons
metadata via the rule-based generator.
"""
import hashlib
import json
import re

from pydantic import BaseModel, Field, ValidationError

from ..config import settings
from ..sources.http import SourceError, make_client, request
from .facts import Material

OPTION_IDS = "abcdef"


class LLMQuestion(BaseModel):
    mechanic: str
    difficulty: int = Field(default=2, ge=1, le=3)
    prompt: str
    options: list[str] = Field(default_factory=list)
    correct_index: int | None = None
    correct_bool: bool | None = None
    correct_order: list[int] | None = None
    explanation: str = ""
    source_id: int
    support_snippet: str


class LLMOutput(BaseModel):
    questions: list[LLMQuestion]


PROMPT = """Ты — редактор викторин. Составь вопросы ТОЛЬКО по фактам из материалов ниже.
Тема: «{topic}».
Нужно: {need}.

Правила:
- Каждый вопрос опирается на один материал: укажи его номер в source_id (число из [S…]).
- support_snippet — ДОСЛОВНАЯ цитата (одно-два предложения) из этого материала, подтверждающая ответ.
  Не перефразируй цитату: она будет автоматически сверена с текстом источника.
- mechanic: "mcq" (4 варианта, correct_index — индекс правильного с 0), "truefalse" (утверждение в prompt,
  options пустой, correct_bool), "ordering" (3–4 события в options, correct_order — индексы options в
  хронологическом порядке).
- difficulty: 1 — факт из вступления, 2 — из основных разделов, 3 — детали.
- Неправильные варианты правдоподобны, но точно неверны по материалам.
- Язык вопросов: русский.

Ответь строго JSON-объектом: {{"questions": [{{"mechanic": "...", "difficulty": 1, "prompt": "...",
"options": ["..."], "correct_index": 0, "correct_bool": null, "correct_order": null,
"explanation": "...", "source_id": 0, "support_snippet": "..."}}]}}

Материалы:
{materials}
"""


def build_materials_text(mat: Material, max_chars: int = 14000) -> str:
    parts, total = [], 0
    for s in ([mat.summary] if mat.summary else []) + mat.sections + ([mat.wikidata] if mat.wikidata else []):
        body = s.text[:1800]
        chunk = f"[S{s.id}] {s.title}\n{body}\n"
        if total + len(chunk) > max_chars:
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n".join(parts)


def _extract_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise SourceError("LLM", "ответ не содержит JSON")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise SourceError("LLM", f"некорректный JSON: {e.msg}") from e


async def _call_gemini(prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
    }
    async with make_client(timeout=settings.llm_timeout) as client:
        d = await request(client, "POST", url, json=body, headers={"x-goog-api-key": settings.gemini_api_key},
                          service="Gemini API", retries=2)
    try:
        return d["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as e:
        raise SourceError("Gemini API", "пустой ответ модели (возможно, сработал фильтр безопасности)") from e


async def _call_groq(prompt: str) -> str:
    body = {
        "model": settings.groq_model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.4,
    }
    async with make_client(timeout=settings.llm_timeout) as client:
        d = await request(client, "POST", "https://api.groq.com/openai/v1/chat/completions", json=body,
                          headers={"Authorization": f"Bearer {settings.groq_api_key}"}, service="Groq API", retries=2)
    try:
        return d["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        raise SourceError("Groq API", "пустой ответ модели") from e


async def call_llm(prompt: str) -> str:
    provider = settings.resolved_llm_provider
    if provider == "gemini":
        return await _call_gemini(prompt)
    if provider == "groq":
        return await _call_groq(prompt)
    raise SourceError("LLM", "ключ не настроен: добавьте GEMINI_API_KEY или GROQ_API_KEY в .env")


def to_candidates(raw: dict, mat: Material) -> tuple[list[dict], list[str]]:
    """Map LLM JSON to internal candidate dicts. Returns (candidates, errors)."""
    try:
        parsed = LLMOutput.model_validate(raw)
    except ValidationError as e:
        return [], [f"ответ LLM не соответствует схеме: {e.errors()[0].get('msg')}"]
    out, errors = [], []
    for i, q in enumerate(parsed.questions):
        src = mat.by_id.get(q.source_id)
        kind = "lead" if src is not None and (src.kind == "summary" or src.meta.get("is_lead")) else (
            src.kind if src is not None else "section")
        opts = [{"id": OPTION_IDS[j], "text": t} for j, t in enumerate(q.options[:6])]
        if q.mechanic == "mcq":
            if q.correct_index is None or not 0 <= q.correct_index < len(opts):
                errors.append(f"вопрос {i + 1}: нет correct_index")
                continue
            answer = opts[q.correct_index]["id"]
        elif q.mechanic == "truefalse":
            if q.correct_bool is None:
                errors.append(f"вопрос {i + 1}: нет correct_bool")
                continue
            answer, opts = q.correct_bool, []
        elif q.mechanic == "ordering":
            if not q.correct_order or sorted(q.correct_order) != list(range(len(opts))):
                errors.append(f"вопрос {i + 1}: correct_order не перестановка")
                continue
            answer = [opts[j]["id"] for j in q.correct_order]
        else:
            errors.append(f"вопрос {i + 1}: неизвестная механика {q.mechanic}")
            continue
        out.append({
            "mechanic": q.mechanic, "difficulty": q.difficulty, "prompt": q.prompt, "options": opts, "answer": answer,
            "explanation": q.explanation, "support_snippet": q.support_snippet, "source_ids": [q.source_id],
            "image_source_id": None,
            "tags": {"fact_key": "llm:" + hashlib.sha1(q.support_snippet.encode()).hexdigest()[:10],
                     "source_kind": kind, "section": src.title if src is not None else "",
                     "section_index": int(src.meta.get("index", 0)) if src is not None else 0,
                     "template": "llm", "origin": "llm"},
        })
    return out, errors


async def generate_llm_candidates(mat: Material, need: str = "6 вопросов mcq, 6 вопросов truefalse, 3 вопроса ordering") -> tuple[list[dict], list[str]]:
    prompt = PROMPT.format(topic=mat.label, need=need, materials=build_materials_text(mat))
    text = await call_llm(prompt)
    return to_candidates(_extract_json(text), mat)
