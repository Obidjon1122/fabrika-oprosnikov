from app.generation.facts import Mat
from app.generation.validate import check_content

SOURCES = {
    1: Mat(1, "section", "Раздел", "u", "Премьера состоялась 26 ноября 2026 года в онлайн-кинотеатре KION."),
    2: Mat(2, "image", "Фото", "u", "На изображении: Владимир Бортко. Связь с темой: режиссёр."),
}


def base(**kw):
    q = {"mechanic": "mcq", "prompt": "Какой год пропущен? «Премьера состоялась 26 ноября ____ года»",
         "options": [{"id": "a", "text": "2026"}, {"id": "b", "text": "2020"}, {"id": "c", "text": "2016"}],
         "answer": "a", "explanation": "", "support_snippet": "Премьера состоялась 26 ноября 2026 года",
         "source_ids": [1], "difficulty": 1}
    q.update(kw)
    return q


def test_valid_question_passes():
    parsed, errors, warnings = check_content(base(), SOURCES)
    assert parsed is not None and errors == [] and warnings == []


def test_snippet_must_be_in_source():
    _, errors, _ = check_content(base(support_snippet="Премьера состоялась в 2025 году в кинотеатре"), SOURCES)
    assert any("цитата не найдена" in e for e in errors)


def test_snippet_check_is_warning_for_editor():
    parsed, errors, warnings = check_content(base(support_snippet="Совсем другой текст, которого нет"), SOURCES,
                                             strict_snippet=False)
    assert parsed is not None and not errors and any("цитата" in w for w in warnings)


def test_normalisation_quotes_stress_yo():
    src = {1: Mat(1, "section", "s", "u", "Ёлка «Новогодняя» стояла в 1999 году.")}
    q = base(support_snippet='елка "новогодняя" стояла в 1999 году', source_ids=[1],
             options=[{"id": "a", "text": "1999"}, {"id": "b", "text": "1998"}, {"id": "c", "text": "2001"}])
    _, errors, _ = check_content(q, src)
    assert errors == []


def test_schema_errors():
    _, e1, _ = check_content(base(answer="z"), SOURCES)
    assert e1
    _, e2, _ = check_content(base(options=[{"id": "a", "text": "2026"}, {"id": "b", "text": "2026 "},
                                            {"id": "c", "text": "1"}]), SOURCES)
    assert any("повторяются" in e for e in e2)
    _, e3, _ = check_content(base(source_ids=[99]), SOURCES)
    assert any("не найдены" in e for e in e3)
    _, e4, _ = check_content(base(mechanic="truefalse", answer="yes"), SOURCES)
    assert e4
    _, e5, _ = check_content(base(mechanic="ordering", answer=["a", "b"]), SOURCES)
    assert any("перестановкой" in e for e in e5)


def test_image_question_requires_image_source():
    q = base(mechanic="image", prompt="Кто на фотографии?", support_snippet="На изображении: Владимир Бортко",
             source_ids=[2], options=[{"id": "a", "text": "Бортко"}, {"id": "b", "text": "Хлебников"},
                                      {"id": "c", "text": "Миркурбанов"}])
    _, errors, _ = check_content(q, SOURCES)
    assert any("изображение" in e for e in errors)
    q["image_source_id"] = 1  # not an image source
    _, errors, _ = check_content(q, SOURCES)
    assert any("не найдено среди медиа" in e for e in errors)
    q["image_source_id"] = 2
    _, errors, warnings = check_content(q, SOURCES)
    assert errors == []


def test_answer_not_in_snippet_is_warning():
    q = base(options=[{"id": "a", "text": "2026"}, {"id": "b", "text": "2020"}, {"id": "c", "text": "2016"}],
             answer="b")
    _, errors, warnings = check_content(q, SOURCES)
    assert not errors and warnings
