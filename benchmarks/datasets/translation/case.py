"""케이스 하나(전사와 기대값)를 sol 이 번역하고, 코드와 Sonnet 이 검사합니다.

코드 검사(빠진 항목, 남은 한글, 기대 문구가 영어 전사에 없음)에 걸리면 다시 번역합니다. Sonnet 의미 대조는
첫 번째로 걸리면 지적을 붙여 다시 번역하고, 두 번째로 걸리면 사람 검토로 넘깁니다(상위 spec 4-2).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from benchmarks.datasets.translation.leaves import Leaf, has_hangul, korean_leaves, replace_leaves
from benchmarks.grading.models.families import Ask, Family

__all__ = ["CaseTranslation", "TranslationPrompts", "TranslationStatus", "translate_case"]

_ATTEMPTS = 2
_MENTION = "must_mention"


class TranslationStatus(StrEnum):
    DONE = "done"
    REVIEW = "review"
    """의미 대조에 두 번 걸렸습니다. 사람이 보기 전에는 셋에 넣지 않습니다."""

    FAILED = "failed"
    """번역기가 답하지 않았거나 코드 검사를 끝내 넘지 못했습니다."""


@dataclass(frozen=True, slots=True)
class TranslationPrompts:
    translate: str
    meaning: str


@dataclass(frozen=True, slots=True)
class CaseTranslation:
    status: TranslationStatus
    document: dict[str, Any] | None
    """`{"case": …, "expect": …}` 의 번역입니다. 실패면 None 입니다."""

    problems: tuple[str, ...]


async def translate_case(
    ask: Ask, prompts: TranslationPrompts, document: dict[str, Any]
) -> CaseTranslation:
    leaves = korean_leaves(document)
    if not leaves:
        return CaseTranslation(TranslationStatus.DONE, document, ())
    feedback: list[str] = []
    translated: dict[str, Any] | None = None
    for _ in range(_ATTEMPTS):
        human = _items(leaves) + _feedback(feedback)
        got = await ask(Family.SOL, prompts.translate, human, _translation_schema(len(leaves)))
        if not got:
            return CaseTranslation(TranslationStatus.FAILED, None, ("번역기가 답하지 않았습니다",))
        texts = {item["id"]: item["text"] for item in got["translations"]}
        if problems := _code_problems(leaves, texts):
            feedback = problems
            continue
        translated = replace_leaves(
            document, {leaf.path: texts[f"T{n}"] for n, leaf in enumerate(leaves, 1)}
        )
        feedback = [
            *_mention_problems(document, translated),
            *await _meaning(ask, prompts, leaves, texts),
        ]
        if not feedback:
            return CaseTranslation(TranslationStatus.DONE, translated, ())
    if translated is None:
        return CaseTranslation(TranslationStatus.FAILED, None, tuple(feedback))
    return CaseTranslation(TranslationStatus.REVIEW, translated, tuple(feedback))


def _items(leaves: Sequence[Leaf]) -> str:
    return "ITEMS:\n" + "\n".join(
        f"T{n} [{leaf.field}] {leaf.text}" for n, leaf in enumerate(leaves, 1)
    )


def _feedback(problems: Sequence[str]) -> str:
    if not problems:
        return ""
    return "\n\nA previous translation had these problems. Fix them:\n" + "\n".join(
        f"- {problem}" for problem in problems
    )


def _code_problems(leaves: Sequence[Leaf], texts: dict[str, str]) -> list[str]:
    ids = [f"T{n}" for n in range(1, len(leaves) + 1)]
    missing = [f"{i} is missing" for i in ids if not texts.get(i, "").strip()]
    korean = [f"{i} still contains Korean" for i in ids if has_hangul(texts.get(i, ""))]
    return missing + korean


def _mention_problems(source: dict[str, Any], translated: dict[str, Any]) -> list[str]:
    """한국어 전사에 그대로 나오던 기대 문구는 영어 전사에도 그대로 나와야 합니다. 안 나오면 맞는 답도 실패합니다."""
    korean = _spoken(source)
    english = _spoken(translated)
    pairs = zip(_mentions(source.get("expect")), _mentions(translated.get("expect")), strict=True)
    return [
        f'must_mention "{en}" does not appear in the English utterances'
        for ko, en in pairs
        if ko.lower() in korean and en.lower() not in english
    ]


def _spoken(document: dict[str, Any]) -> str:
    return "\n".join(line["text"] for line in document["case"]["utterances"]).lower()


def _mentions(value: Any, inside: bool = False) -> list[str]:
    if isinstance(value, dict):
        return [m for key, item in value.items() for m in _mentions(item, key == _MENTION)]
    if isinstance(value, list):
        return [m for item in value for m in _mentions(item, inside)]
    return [value] if inside and isinstance(value, str) else []


async def _meaning(
    ask: Ask, prompts: TranslationPrompts, leaves: Sequence[Leaf], texts: dict[str, str]
) -> list[str]:
    pairs = "PAIRS:\n" + "\n".join(
        f"T{n} [{leaf.field}] KO: {leaf.text} || EN: {texts[f'T{n}']}"
        for n, leaf in enumerate(leaves, 1)
    )
    got = await ask(Family.SONNET, prompts.meaning, pairs, _meaning_schema(len(leaves)))
    if got is None:
        return ["the meaning check did not answer"]
    return [f"{p['id']} ({p['kind']}): {p['note']}" for p in got["problems"]]


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _ids(count: int) -> dict[str, Any]:
    return {"type": "string", "enum": [f"T{n}" for n in range(1, count + 1)]}


def _translation_schema(count: int) -> dict[str, Any]:
    item = _object({"id": _ids(count), "text": {"type": "string"}})
    return _object({"translations": {"type": "array", "items": item}})


def _meaning_schema(count: int) -> dict[str, Any]:
    kinds = {"type": "string", "enum": ["name", "number", "status", "negation"]}
    item = _object({"id": _ids(count), "kind": kinds, "note": {"type": "string"}})
    return _object({"problems": {"type": "array", "items": item}})
