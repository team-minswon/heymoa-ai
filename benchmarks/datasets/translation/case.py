"""케이스 하나(전사와 기대값)를 sol 이 번역하고, 코드와 Sonnet 이 검사합니다.

코드 검사(빠진 항목, 남은 한글, 읽히지 않는 금지 정규식)에 걸리면 다시 번역합니다. 기대 문구가 영어 근거에 없거나
Sonnet 의미 대조에 걸리면 지적을 붙여 한 번 더 번역하고, 두 번째로 걸리면 사람 검토로 넘깁니다(상위 spec 4-2).

번역 단위는 한글이 든 **줄**이고 같은 줄은 한 번만 옮깁니다. 검색 결과와 전사에 같은 줄이 있으면 같은 번역을
받아야 검색 대역이 그 줄을 찾습니다. 긴 회의는 줄이 수천이라 묶음으로 나눠 부릅니다.
"""

import asyncio
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from benchmarks.datasets.translation.leaves import Leaf, has_hangul, korean_leaves, replace_leaves
from benchmarks.grading.models.families import Ask, Family

__all__ = ["CaseTranslation", "TranslationPrompts", "TranslationStatus", "translate_case"]

_ATTEMPTS = 2
_MENTION = "must_mention"
_PATTERN = "must_not_match"
_EXPECT = "expect"
_CHUNK_CHARS = 6000
"""한 호출에 싣는 한글 글자 수입니다. 짧은 케이스는 한 묶음이고, 긴 회의(수만 자)만 나뉩니다. 구조화 출력이 잘리지
않을 만큼 작게 둡니다."""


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


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    field: str
    """처음 나온 자리입니다(`turns.expect.must_mention`). 번역기에 보여 줍니다."""


async def translate_case(
    ask: Ask, prompts: TranslationPrompts, document: dict[str, Any]
) -> CaseTranslation:
    leaves = korean_leaves(document)
    if not leaves:
        return CaseTranslation(TranslationStatus.DONE, document, ())
    chunks = _chunks(_lines(leaves))
    english: dict[str, str] = {}
    feedback: dict[int, list[str]] = {}
    pending = set(range(len(chunks)))
    unchecked: set[int] = set()
    translated: dict[str, Any] | None = None
    for _ in range(_ATTEMPTS):
        got = await _translate_round(ask, prompts, chunks, pending, feedback)
        if got is None:
            return CaseTranslation(TranslationStatus.FAILED, None, ("번역기가 답하지 않았습니다",))
        texts, feedback = got
        english |= texts
        unchecked |= pending - feedback.keys()
        if feedback:
            pending = set(feedback)
            continue
        translated = replace_leaves(
            document, {leaf.path: _english_of(leaf.text, english) for leaf in leaves}
        )
        feedback = _by_chunk(
            chunks,
            _mention_problems(document, translated, english),
            await _meaning(ask, prompts, [chunks[n] for n in sorted(unchecked)], english),
        )
        unchecked = set()
        if not feedback:
            return CaseTranslation(TranslationStatus.DONE, translated, ())
        pending = set(feedback)
    problems = tuple(problem for each in feedback.values() for problem in each)
    if translated is None:
        return CaseTranslation(TranslationStatus.FAILED, None, problems)
    return CaseTranslation(TranslationStatus.REVIEW, translated, problems)


async def _translate_round(
    ask: Ask,
    prompts: TranslationPrompts,
    chunks: Sequence[Sequence[_Line]],
    pending: set[int],
    feedback: dict[int, list[str]],
) -> tuple[dict[str, str], dict[int, list[str]]] | None:
    """걸린 묶음만 다시 옮깁니다. (통과한 번역, 코드 검사에 걸린 묶음의 지적)이고, 답이 없는 묶음이 있으면 None 입니다."""
    order = sorted(pending)
    got = await asyncio.gather(
        *(_translate_chunk(ask, prompts, chunks[n], feedback.get(n, [])) for n in order)
    )
    if any(texts is None for texts, _ in got):
        return None
    texts = {line: text for each, _ in got for line, text in (each or {}).items()}
    return texts, {n: problems for n, (_, problems) in zip(order, got, strict=True) if problems}


def _lines(leaves: Sequence[Leaf]) -> list[_Line]:
    """한글이 든 줄을 처음 나온 순서로 한 번씩 모읍니다."""
    seen: dict[str, _Line] = {}
    for leaf in leaves:
        for line in leaf.text.split("\n"):
            if has_hangul(line) and line not in seen:
                seen[line] = _Line(line, leaf.field)
    return list(seen.values())


def _chunks(lines: Sequence[_Line]) -> list[list[_Line]]:
    chunks: list[list[_Line]] = [[]]
    size = 0
    for line in lines:
        if chunks[-1] and size + len(line.text) > _CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(line)
        size += len(line.text)
    return chunks


def _english_of(text: str, english: dict[str, str]) -> str:
    return "\n".join(english.get(line, line) for line in text.split("\n"))


async def _translate_chunk(
    ask: Ask, prompts: TranslationPrompts, chunk: Sequence[_Line], feedback: Sequence[str]
) -> tuple[dict[str, str] | None, list[str]]:
    """묶음 하나를 옮깁니다. (한국어 줄 → 영어, 코드 검사 지적)이고, 답이 없으면 번역은 None 입니다."""
    human = _items(chunk) + _feedback(feedback)
    got = await ask(Family.SOL, prompts.translate, human, _translation_schema(len(chunk)))
    if not got:
        return None, []
    texts = {item["id"]: item["text"] for item in got["translations"]}
    if problems := _code_problems(chunk, texts):
        return {}, problems
    return {line.text: texts[f"T{n}"] for n, line in enumerate(chunk, 1)}, []


def _items(chunk: Sequence[_Line]) -> str:
    return "ITEMS:\n" + "\n".join(
        f"T{n} [{line.field}] {line.text}" for n, line in enumerate(chunk, 1)
    )


def _feedback(problems: Sequence[str]) -> str:
    if not problems:
        return ""
    return "\n\nA previous translation had these problems. Fix them:\n" + "\n".join(
        f"- {problem}" for problem in problems
    )


def _code_problems(chunk: Sequence[_Line], texts: dict[str, str]) -> list[str]:
    problems = []
    for n, line in enumerate(chunk, 1):
        text = texts.get(f"T{n}", "")
        if not text.strip():
            problems.append(f"T{n} is missing")
        elif has_hangul(text):
            problems.append(f"T{n} still contains Korean")
        elif line.field.endswith(_PATTERN) and not _compiles(text):
            problems.append(f"T{n} is a regular expression and must stay a valid Python regex")
    return problems


def _compiles(pattern: str) -> bool:
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _mention_problems(
    source: dict[str, Any], translated: dict[str, Any], english: dict[str, str]
) -> list[tuple[str, str]]:
    """한국어 근거에 나오던 기대 문구 묶음은 영어 근거에도 하나 이상 나와야 합니다. 안 나오면 맞는 답도 실패합니다.

    Returns:
        (지적을 받을 한국어 줄, 지적) 입니다. 지적은 영어 근거에서 그 문구를 고를 수 있게 근거 줄의 번역을 싣습니다.
    """
    korean = _evidence(source)
    lowered = "\n".join(korean).lower()
    spoken = "\n".join(_evidence(translated)).lower()
    pairs = zip(_mention_groups(source), _mention_groups(translated), strict=True)
    problems = []
    for ko_group, en_group in pairs:
        said = [ko for ko in ko_group if ko.lower() in lowered]
        if not said or any(en.lower() in spoken for en in en_group):
            continue
        lines = [english.get(line, line) for line in korean if said[0].lower() in line.lower()]
        problems.append(
            (
                ko_group[0],
                f"must_mention {en_group} does not appear in the English evidence; "
                f'reuse the wording of this translated line: "{lines[0]}"',
            )
        )
    return problems


def _evidence(document: dict[str, Any]) -> list[str]:
    """케이스에서 기대값이 아닌 문자열을 줄 단위로 모읍니다. 전사·검색 결과·지식·외부 응답이 여기 듭니다."""
    return [line for text in _strings(document["case"]) for line in text.split("\n")]


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            if key != _EXPECT:
                yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def _mention_groups(value: Any) -> list[list[str]]:
    """`must_mention` 의 묶음입니다. 문자열 하나는 혼자 묶음이고, 안쪽 목록은 그중 하나만 있으면 되는 묶음입니다."""
    if isinstance(value, dict):
        return [
            group
            for key, item in value.items()
            for group in (_listed(item) if key == _MENTION else _mention_groups(item))
        ]
    if isinstance(value, list):
        return [group for item in value for group in _mention_groups(item)]
    return []


def _listed(mentions: Any) -> list[list[str]]:
    if not isinstance(mentions, list):
        return []
    return [
        [item] if isinstance(item, str) else [each for each in item if isinstance(each, str)]
        for item in mentions
        if isinstance(item, (str, list))
    ]


async def _meaning(
    ask: Ask,
    prompts: TranslationPrompts,
    chunks: Sequence[Sequence[_Line]],
    english: dict[str, str],
) -> list[tuple[str, str]]:
    found = await asyncio.gather(*(_meaning_chunk(ask, prompts, c, english) for c in chunks))
    return [problem for each in found for problem in each]


async def _meaning_chunk(
    ask: Ask, prompts: TranslationPrompts, chunk: Sequence[_Line], english: dict[str, str]
) -> list[tuple[str, str]]:
    pairs = "PAIRS:\n" + "\n".join(
        f"T{n} [{line.field}] KO: {line.text} || EN: {english[line.text]}"
        for n, line in enumerate(chunk, 1)
    )
    got = await ask(Family.SONNET, prompts.meaning, pairs, _meaning_schema(len(chunk)))
    if got is None:
        return [(chunk[0].text, "the meaning check did not answer")]
    return [
        (chunk[int(p["id"][1:]) - 1].text, f"{p['id']} ({p['kind']}): {p['note']}")
        for p in got["problems"]
    ]


def _by_chunk(
    chunks: Sequence[Sequence[_Line]], *found: list[tuple[str, str]]
) -> dict[int, list[str]]:
    """지적을 그 줄이 든 묶음으로 나눕니다. 다시 번역할 때 그 묶음만 부릅니다.

    번호(`T3`)는 묶음 안 번호라, 다시 번역하는 같은 묶음에서 그대로 통합니다.
    """
    where = {line.text: n for n, chunk in enumerate(chunks) for line in chunk}
    grouped: dict[int, list[str]] = {}
    for problems in found:
        for line, problem in problems:
            grouped.setdefault(where.get(line, 0), []).append(problem)
    return grouped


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
