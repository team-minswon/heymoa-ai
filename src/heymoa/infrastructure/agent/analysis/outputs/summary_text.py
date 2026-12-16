"""요약 모델이 본문에 섞어 낸 번호·표식과 회의 언어가 아닌 혼잣말을 거릅니다."""

import re
import unicodedata
from collections.abc import Callable

from heymoa.domain.value_objects.language import Language

__all__ = ["clean_summary_text"]

_LABELS = re.compile(r"[ \t]*[\(\[]?\b[PDT]\d+(?:[ \t]*[,·/][ \t]*[PDT]\d+)*\b[\)\]]?")
_MARKERS = re.compile(r"(?<!\w)\[[^\[\]\n]*\]")
_LIST_PREFIX = re.compile(r"^\s*(?:\d+[.)]\s+|[-*•]\s+)", re.MULTILINE)
_SENTENCES = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_LATIN_WORD = re.compile(r"\b[A-Za-z]+(?:['’][A-Za-z]+)*\b")
_TEXT_SCRIPTS = ("LATIN", "HANGUL", "CJK", "IDEOGRAPHIC")
_KOREAN_SCRIPTS = ("HANGUL", "CJK", "IDEOGRAPHIC")
_TECHNICAL_SYMBOLS = frozenset("+−=<>≤≥≠×÷±$₩€£°~")


def clean_summary_text(text: str, language: Language) -> str:
    """요약 본문에서 번호·표식과 혼잣말을 거릅니다.

    Args:
        language: 회의 언어입니다. 이 언어와 다른 문자 체계로 쓴 문장을 지웁니다.

    Returns:
        거른 본문입니다. 거른 뒤 비었으면 빈 문자열입니다.
    """
    is_foreign = _FOREIGN_SENTENCE[language]
    shown = unicodedata.normalize("NFC", text)
    shown = _LIST_PREFIX.sub("", _MARKERS.sub("", _LABELS.sub("", shown)))
    shown = _strip_broken_tail(shown)
    shown = "".join(char for char in shown if _is_text_character(char))
    sentences = (part.strip() for part in _SENTENCES.split(shown))
    shown = " ".join(
        part for part in sentences if any(char.isalnum() for char in part) and not is_foreign(part)
    )
    return re.sub(r"\s+([.,!?。！？])", r"\1", " ".join(shown.split()))


def _strip_broken_tail(text: str) -> str:
    """짝 없는 중괄호부터 뒤를 자릅니다. 정상 설정 표기는 그대로 둡니다."""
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


def _has_korean_script(text: str) -> bool:
    return any(unicodedata.name(char, "").startswith(_KOREAN_SCRIPTS) for char in text)


def _is_english_sentence(text: str) -> bool:
    if _has_korean_script(text):
        return False
    words = _LATIN_WORD.findall(text)
    return bool(words) and (len(words) > 1 or text.endswith((".", "!", "?")))


def _is_korean_sentence(text: str) -> bool:
    """라틴 단어 없이 한글·한자로만 쓴 문장인지 봅니다."""
    return _has_korean_script(text) and not _LATIN_WORD.search(text)


_FOREIGN_SENTENCE: dict[Language, Callable[[str], bool]] = {
    Language.KO: _is_english_sentence,
    Language.EN: _is_korean_sentence,
}
