"""Text helpers shared by sources, generator and validator."""
import html
import re
import unicodedata

STRESS = "́"
YEAR_RE = re.compile(r"(?<![\d.,])(1[0-9]{3}|20[0-4][0-9])(?![\d,]|\.\d)")
TAG_RE = re.compile(r"<[^>]+>")

# Abbreviations after which a period does not end a sentence (ru + en).
_ABBREV = {
    "г", "гг", "т", "е", "д", "др", "им", "ул", "см", "н", "э", "тыс", "млн", "млрд", "руб",
    "св", "ст", "род", "англ", "нем", "фр", "лат", "итал", "исп", "греч", "араб", "кит", "яп",
    "мн", "т.е", "т.д", "т.п", "пр", "проф", "акад", "ген", "кв", "км", "м", "мин", "сек", "ок",
    "прим", "р", "вв", "в", "a", "mr", "mrs", "dr", "st", "jr", "sr", "vs", "no", "etc", "inc",
}


def strip_html(s: str | None) -> str:
    if not s:
        return ""
    s = TAG_RE.sub(" ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def clean_text(s: str | None) -> str:
    """Canonical form of stored source text: no stress marks, no odd spaces."""
    if not s:
        return ""
    s = unicodedata.normalize("NFC", s.replace(STRESS, ""))
    s = s.replace(" ", " ").replace("​", "").replace(" ", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    return s.strip()


def normalize(s: str | None) -> str:
    """Normalisation used for comparisons (snippet must be found in source, duplicate options)."""
    if not s:
        return ""
    s = clean_text(s).lower().replace("ё", "е")
    s = re.sub(r"[«»“”„\"'`’]", '"', s)
    s = re.sub(r"[‐‑‒–—―]", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" .;:,")


def snippet_in_text(snippet: str, text: str) -> bool:
    sn = normalize(snippet)
    return bool(sn) and sn in normalize(text)


def split_sentences(text: str) -> list[str]:
    """Rule-based sentence splitter for ru/en encyclopedia text."""
    out: list[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        start = 0
        for m in re.finditer(r"[.!?…]+[»\")]*\s+(?=[«\"(]?[A-ZА-ЯЁ0-9])", para):
            end = m.end()
            chunk = para[start:end]
            # word right before the period
            before = re.search(r"([\w.]+)[.!?…]+[»\")]*\s+$", chunk)
            word = (before.group(1) if before else "").lower().rstrip(".")
            if word in _ABBREV or (len(word) == 1 and word.isalpha()):
                continue  # abbreviation or initial ("И. В. Сталин")
            if chunk.count("«") > chunk.count("»"):
                continue  # inside a quoted title: «Сойка-пересмешница. Часть 1»
            out.append(chunk.strip())
            start = end
        tail = para[start:].strip()
        if tail:
            out.append(tail)
    return out


def years_in(s: str) -> list[int]:
    return [int(y) for y in YEAR_RE.findall(s)]


def short(s: str, n: int = 160) -> str:
    s = s.strip()
    if len(s) <= n:
        return s
    cut = s[: n - 1]
    sp = cut.rfind(" ")
    if sp > n * 0.6:
        cut = cut[:sp]
    return cut.rstrip(",;: ") + "…"


def strip_parenthetical(title: str) -> str:
    """'Сталин (сериал)' -> 'Сталин'."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()


def display_name(title: str) -> str:
    """'Сталин, Иосиф Виссарионович' -> 'Иосиф Виссарионович Сталин'; keeps other titles."""
    base = strip_parenthetical(title)
    if base.count(",") == 1:
        last, first = [p.strip() for p in base.split(",")]
        if last and first and len(first.split()) <= 4 and not any(ch.isdigit() for ch in base):
            return f"{first} {last}"
    return base


MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]
MONTHS_NOM = [
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
]
