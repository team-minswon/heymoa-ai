"""요약 모델이 본문에 섞어 낸 번호·표식과 다른 언어의 혼잣말을 거릅니다."""

import re
import unicodedata

__all__ = ["clean_summary_text"]

_LABELS = re.compile(r"[ \t]*[\(\[]?\b[PDT]\d+(?:[ \t]*[,·/][ \t]*[PDT]\d+)*\b[\)\]]?")
_MARKERS = re.compile(r"(?<!\w)\[[^\[\]\n]*\]")
_LIST_PREFIX = re.compile(r"^\s*(?:\d+[.)]\s+|[-*•]\s+)", re.MULTILINE)
_SENTENCES = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_LATIN_WORD = re.compile(r"\b[A-Za-z]+(?:['’][A-Za-z]+)*\b")
_TEXT_SCRIPTS = ("LATIN", "HANGUL", "CJK", "IDEOGRAPHIC")
_TECHNICAL_SYMBOLS = frozenset("+−=<>≤≥≠×÷±$₩€£°~")


def clean_summary_text(text: str) -> str:
    """정상 수치·기술명은 보존하고, 거른 뒤 비었으면 빈 문자열을 돌려줍니다."""
    shown = unicodedata.normalize("NFC", text)
    shown = _LIST_PREFIX.sub("", _MARKERS.sub("", _LABELS.sub("", shown)))
    shown = _strip_broken_tail(shown)
    shown = "".join(char for char in shown if _is_text_character(char))
    sentences = (part.strip() for part in _SENTENCES.split(shown))
    shown = " ".join(
        part
        for part in sentences
        if any(char.isalnum() for char in part) and not _is_english_sentence(part)
    )
    return re.sub(r"\s+([.,!?。！？])", r"\1", " ".join(shown.split()))


def _strip_broken_tail(text: str) -> str:
    """짝 없는 중괄호부터 자르고, 정상 설정 표기는 보존합니다."""
    openings: list[int] = []
    for index, char in enumerate(text):
        if char == "{":
            openings.append(index)
        elif char == "}":
            if not openings:
                return text[:index]
            openings.pop()
    return text[: openings[0]] if openings else text


def _is_text_character(char: str) -> bool:
    if char.isspace() or char in _TECHNICAL_SYMBOLS:
        return True
    category = unicodedata.category(char)
    if category.startswith(("N", "P")):
        return True
    return unicodedata.name(char, "").startswith(_TEXT_SCRIPTS)


def _is_english_sentence(text: str) -> bool:
    if any(
        unicodedata.name(char, "").startswith(("HANGUL", "CJK", "IDEOGRAPHIC")) for char in text
    ):
        return False
    words = _LATIN_WORD.findall(text)
    return bool(words) and (len(words) > 1 or text.endswith((".", "!", "?")))
