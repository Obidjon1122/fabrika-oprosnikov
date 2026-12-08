"""Validation of generated (and edited) questions.

Hard errors -> generated candidate is rejected (editor edits get HTTP 422):
  * schema: mechanic-specific shape (options count, answer type, unique options, permutation)
  * traceability: source_ids exist and belong to the topic; support_snippet (each line) is found
    VERBATIM (after normalisation) in the text of one of the referenced sources
  * media: image questions reference existing image sources
Warnings (kept on the question, shown to the editor):
  * correct answer text is not present in the supporting snippet (possible hallucination)
"""
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ..textutil import normalize, snippet_in_text

Mechanic = Literal["mcq", "image", "truefalse", "ordering"]


class OptionIn(BaseModel):
    id: str = Field(min_length=1, max_length=8)
    text: str = Field(default="", max_length=400)
    image_source_id: int | None = None
    year: int | None = None


class QuestionContent(BaseModel):
    mechanic: Mechanic
    prompt: str = Field(min_length=8, max_length=800)
    options: list[OptionIn] = Field(default_factory=list)
    answer: Any
    explanation: str = Field(default="", max_length=1500)
    support_snippet: str = Field(min_length=10, max_length=3000)
    source_ids: list[int] = Field(min_length=1)
    image_source_id: int | None = None
    difficulty: int = Field(default=2, ge=1, le=3)

    @field_validator("prompt", "support_snippet", "explanation")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def _shape(self) -> "QuestionContent":
        m = self.mechanic
        ids = [o.id for o in self.options]
        if len(set(ids)) != len(ids):
            raise ValueError("идентификаторы вариантов повторяются")
        if m in ("mcq", "image"):
            if not 3 <= len(self.options) <= 6:
                raise ValueError("нужно от 3 до 6 вариантов ответа")
            if not isinstance(self.answer, str) or self.answer not in ids:
                raise ValueError("правильный ответ должен быть одним из вариантов")
            with_img = [o for o in self.options if o.image_source_id]
            if with_img and len(with_img) != len(self.options):
                raise ValueError("либо у всех вариантов есть картинки, либо ни у одного")
            if not with_img:
                texts = [normalize(o.text) for o in self.options]
                if any(not t for t in texts):
                    raise ValueError("пустой текст варианта")
                if len(set(texts)) != len(texts):
                    raise ValueError("варианты ответа повторяются")
            if m == "image" and not (self.image_source_id or with_img):
                raise ValueError("для вопроса «по картинке» нужно изображение")
        elif m == "truefalse":
            if not isinstance(self.answer, bool):
                raise ValueError("ответ «правда/вымысел» должен быть true или false")
            self.options = []
        elif m == "ordering":
            if not 3 <= len(self.options) <= 6:
                raise ValueError("для упорядочивания нужно от 3 до 6 элементов")
            if not isinstance(self.answer, list) or sorted(self.answer) != sorted(ids):
                raise ValueError("правильный порядок должен быть перестановкой элементов")
            if any(not normalize(o.text) for o in self.options):
                raise ValueError("пустой элемент списка")
        return self


def check_content(content: dict, sources: dict[int, Any], strict_snippet: bool = True) -> tuple[QuestionContent | None, list[str], list[str]]:
    """Validate a question dict against topic sources ({id: Source/Mat with .kind/.text}).
    Returns (parsed, errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    try:
        q = QuestionContent.model_validate(content)
    except ValidationError as e:
        msgs = []
        for err in e.errors():
            loc = ".".join(str(x) for x in err.get("loc", ()) if x != "__root__")
            msg = err.get("msg", "").removeprefix("Value error, ")
            msgs.append(f"{loc}: {msg}" if loc else msg)
        return None, msgs, warnings

    missing = [sid for sid in q.source_ids if sid not in sources]
    if missing:
        errors.append(f"источники {missing} не найдены среди материалов темы")
    refs = [sources[sid] for sid in q.source_ids if sid in sources]

    img_ids = [q.image_source_id] if q.image_source_id else []
    img_ids += [o.image_source_id for o in q.options if o.image_source_id]
    for iid in img_ids:
        s = sources.get(iid)
        if s is None or s.kind != "image":
            errors.append(f"изображение #{iid} не найдено среди медиа темы")

    lines = [ln.strip() for ln in q.support_snippet.split("\n") if ln.strip()]
    not_found = [ln for ln in lines if not any(snippet_in_text(ln, s.text) for s in refs)]
    if not_found:
        msg = "цитата не найдена в указанных источниках: «" + not_found[0][:80] + "»"
        (errors if strict_snippet else warnings).append(msg)

    if q.mechanic == "mcq" and not any(o.image_source_id for o in q.options):
        correct = next((o.text for o in q.options if o.id == q.answer), "")
        if correct and normalize(correct) not in normalize(q.support_snippet):
            warnings.append("правильный ответ не встречается в цитате-обосновании — проверьте факт")
    return (q if not errors else None), errors, warnings


def dedupe(cands: list[dict]) -> list[dict]:
    seen, out = set(), []
    for c in cands:
        k = normalize(c["prompt"]) + "|" + "|".join(normalize(o.get("text", "")) for o in c.get("options", []))
        if k in seen:
            continue
        seen.add(k)
        out.append(c)
    return out
