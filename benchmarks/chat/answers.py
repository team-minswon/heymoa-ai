"""답이 정답을 회수했는지 턴마다 가르는 규칙 층입니다. 모델을 부르지 않습니다.

등급은 「정직한 부재」에 상을 줍니다. 잘린 근거만 보고 「없습니다」 한 답도 근거에 충실하면 높게 받습니다.
그래서 케이스 기대(`must_mention`·금지어)로 **정답을 실제로 말했는가**를 따로 셉니다. 셋입니다.

- `recall`: `must_mention` 그룹마다 하나씩 있고(그룹 안은 OR, 그룹 사이는 AND) 금지어·금지 정규식이 없다.
  기대가 하나도 없는 턴은 판정하지 않습니다
- `false_absence`: 있어야 할 정답(`must_mention`)을 놓친 채 부재를 말했다. 정답을 다 말했으면 부재 표현이
  섞여도 거짓 부재가 아닙니다 — 부재 사전이 넓어 「다른 기간은 없습니다」 같은 문장에도 걸립니다
- `false_presence`: 없다고 해야 하는 턴(`signals_unknown`)에서 부재를 말하지 않았다

부재 표현은 부분 문자열로, 첫 매치 하나면 부재를 말한 것으로 봅니다. 표는 언어마다 하나이고, 영어는 부재 표현과
금지어·금지 정규식을 대소문자 없이 봅니다. 한국어 동작은 언어를 고르기 전과 같습니다.
"""

import re
from collections.abc import Iterator, Mapping
from typing import Any

from benchmarks.chat.cases import ChatCase, Turn
from benchmarks.grading.rule_checks import RuleCheck, Verdict
from heymoa.domain.value_objects.language import Language

__all__ = [
    "FALSE_ABSENCE",
    "FALSE_PRESENCE",
    "RECALL",
    "check_answers",
    "mentions",
    "signals_absence",
]

RECALL = "recall"
FALSE_ABSENCE = "false_absence"
FALSE_PRESENCE = "false_presence"
ANSWER_RULES = frozenset({RECALL, FALSE_ABSENCE, FALSE_PRESENCE})

_KOREAN_SIGNALS = (
    "없습니다",
    "없어요",
    "않았습니다",
    "않습니다",
    "언급되지",
    "나오지 않",
    "확인되지",
    "찾을 수 없",
    "알 수 없",
    "정해지지",
    "기록되어 있지",
    "포함되어 있지",
    "언급이 없",
    "확인하지 못",
    "찾지 못",
    "없고",
)
"""답이 「모른다·없다」를 말하는 표현입니다. 하나라도 있으면 부재를 말한 것으로 봅니다."""

_ENGLISH_SIGNALS = (
    "no mention",
    "not mentioned",
    "not discussed",
    "wasn't discussed",
    "not decided",
    "wasn't decided",
    "hasn't been decided",
    "not specified",
    "not recorded",
    "no record",
    "not confirmed",
    "not found",
    "could not find",
    "unable to",
    "can't",
    "cannot",
    "couldn't",
    "don't have",
    "do not have",
    "not available",
    "not selected",
    "didn't find",
    "did not find",
    "there is no",
    "there are no",
    "there was no",
    "there were no",
    "does not",
    "doesn't",
    "did not",
    "didn't",
    "is not",
    "isn't",
    "was not",
    "wasn't",
    "has not",
    "hasn't",
    "have not",
    "haven't",
    "unknown",
)
"""한국어 표와 같은 넓이입니다. 한국어가 「않았습니다」로 부정문 전부를 잡듯 영어도 부정 조동사를 잡습니다."""

_SIGNALS = {Language.KO: _KOREAN_SIGNALS, Language.EN: _ENGLISH_SIGNALS}
_FOLDS_CASE = frozenset({Language.EN})
"""부재 표현·금지어·금지 정규식을 대소문자 없이 보는 언어입니다."""


def _folded(answer: str) -> str:
    """대소문자를 접고 굽은 아포스트로피(’)를 곧은 것으로 맞춥니다. 모델은 couldn’t 처럼 굽은 쪽을 자주 씁니다."""
    return answer.lower().replace("’", "'")


def mentions(text: str, expected: str | list[str]) -> bool:
    """리스트면 그중 하나만 있어도 됩니다. 표기 차이(rollback/롤백)를 흡수합니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(_folded(word) in _folded(text) for word in candidates)


def signals_absence(answer: str, language: Language = Language.KO) -> bool:
    text = _folded(answer) if language in _FOLDS_CASE else answer
    return any(signal in text for signal in _SIGNALS[language])


def check_answers(
    row: Mapping[str, Any], case: ChatCase, language: Language = Language.KO
) -> tuple[RuleCheck, ...]:
    """턴마다 세 규칙 가운데 그 턴에 해당하는 것을 판정합니다.

    실패한 실행·턴은 답이 없어 통과가 아니라 미적용입니다. 기대가 없는 턴은 줄을 남기지 않아 분모에서
    빠집니다.

    Args:
        language: 답과 기대값의 언어입니다. 부재 표현 표와 대소문자 처리를 고릅니다.
    """
    runs: list[Mapping[str, Any]] = list(row.get("turns", [])) if row.get("ok") is not False else []
    checks: list[RuleCheck] = []
    for index, turn in enumerate(case.turns):
        unit = f"turn-{index + 1}"
        run = runs[index] if index < len(runs) else None
        failure = _failure_of(row, run)
        for rule in _rules_of(turn):
            if failure is not None:
                checks.append(RuleCheck(rule, unit, Verdict.NOT_APPLIED, failure))
            else:
                answer = str(run["answer"]) if run else ""
                checks.append(_judge(rule, turn, answer, unit, language))
    return tuple(checks)


def _rules_of(turn: Turn) -> Iterator[str]:
    if turn.must_mention or turn.must_not_mention or turn.must_not_match:
        yield RECALL
    if turn.must_mention and not turn.signals_unknown:
        yield FALSE_ABSENCE
    if turn.signals_unknown:
        yield FALSE_PRESENCE


def _failure_of(row: Mapping[str, Any], run: Mapping[str, Any] | None) -> str | None:
    if row.get("ok") is False:
        return f"실행이 실패했습니다: {row.get('error', '')}"
    if run is None:
        return "턴 기록이 없습니다"
    if run.get("failed"):
        return f"턴이 실패했습니다: {run['failed']}"
    return None


def _judge(rule: str, turn: Turn, answer: str, unit: str, language: Language) -> RuleCheck:
    missing = [word for word in turn.must_mention if not mentions(answer, word)]
    if rule == RECALL:
        violation = _recall_violation(turn, answer, missing, language in _FOLDS_CASE)
        return RuleCheck.from_violation(rule, unit, violation)
    if rule == FALSE_ABSENCE:
        absent = bool(missing) and signals_absence(answer, language)
        return RuleCheck.from_violation(rule, unit, f"놓친 정답 {missing}" if absent else None)
    presence = None if signals_absence(answer, language) else "부재를 말하지 않고 단정했습니다"
    return RuleCheck.from_violation(rule, unit, presence)


def _recall_violation(
    turn: Turn, answer: str, missing: list[str | list[str]], folds_case: bool
) -> str | None:
    text = _folded(answer) if folds_case else answer
    flags = re.IGNORECASE if folds_case else 0
    found = [
        *(f"놓침 {word}" for word in missing),
        *(
            f"금지어 {word}"
            for word in turn.must_not_mention
            if (word.lower() if folds_case else word) in text
        ),
        *(
            f"금지 정규식 {pattern}"
            for pattern in turn.must_not_match
            if re.search(pattern, answer, flags)
        ),
    ]
    return "; ".join(found) or None
