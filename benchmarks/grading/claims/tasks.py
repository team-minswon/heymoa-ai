"""주장 단위 판정 과제 1~4 를 판정자에게 묻습니다.

판정자 답은 등급 판정자와 같은 경계(`benchmarks.grading.models.client.ask_judge`)로 받고 타입 검사 뒤 필드 간 검사를 합니다.
형식이 틀리거나 검사를 어기면 예외 대신 판정 실패(분해는 분해 실패)와 사유를 돌려줍니다 — 그 단위를 결측으로
세야 합니다. 호출 자체가 터진 것(네트워크·시간 초과)은 올려 보내고, 단위마다 격리는 부르는 루프가 합니다
(`grade_units` 와 같습니다).
"""

import hashlib
import json
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from benchmarks.grading.claims.checks import (
    check_coverage,
    check_decomposition,
    check_label,
    check_relation,
)
from benchmarks.grading.claims.model_io.inputs import (
    CoverageInput,
    DecompositionInput,
    LabelInput,
    RelationInput,
)
from benchmarks.grading.claims.model_io.outputs import (
    ClaimCoverage,
    ClaimDecomposition,
    ClaimKind,
    ClaimLabel,
    CoverageLabel,
    JudgedStatus,
    Origin,
    RelationValidity,
)
from benchmarks.grading.claims.model_io.rendering import (
    render_coverage,
    render_decomposition,
    render_label,
    render_relation,
)
from benchmarks.grading.claims.templates import ClaimPromptSnapshot, load_relation_kinds
from benchmarks.grading.models.client import JudgeAnswer, ask_judge

__all__ = [
    "Claim",
    "Outcome",
    "Verdict",
    "ask_claim_judge",
    "checked_output",
    "claim_id",
    "claims_of",
    "cover_claim",
    "decompose",
    "is_supported",
    "judge_relation",
    "label_claim",
]


class Outcome(StrEnum):
    """판정 단위 하나가 어떻게 끝났나입니다. 판정함만 라벨 지표의 분모에 듭니다."""

    JUDGED = "판정함"
    INSUFFICIENT = "입력 불충분"
    NOT_APPLICABLE = "해당 없음"
    JUDGE_FAILED = "판정 실패"
    DECOMPOSITION_FAILED = "분해 실패"
    RULE_REJECTED = "규칙 위반"
    """규칙 층이 먼저 걸러 판정자에게 보내지 않았습니다. 분모에서 빼고 수를 셉니다."""
    NOT_COMPUTABLE = "계산 불가"
    """판정에 필요한 기준이 데이터셋에 없습니다. 사유를 남기고 값을 내지 않습니다."""


@dataclass(frozen=True, slots=True)
class Verdict[T: BaseModel]:
    """판정 단위 하나의 결과입니다. 검사를 통과한 답만 `output` 에 있습니다."""

    outcome: Outcome
    reason: str
    """판정자의 이유이거나, 판정을 못 했으면 무엇을 어겼는지입니다."""

    output: T | None
    raw: dict[str, Any] | None = None
    """판정자가 낸 도구 인자 그대로입니다. 판정자를 부르지 않았으면 비어 있습니다."""


@dataclass(frozen=True, slots=True)
class Claim:
    """분해한 주장 하나입니다. id 는 조건 사이에서 같은 주장을 잇습니다."""

    claim_id: str
    text: str
    kind: ClaimKind
    origins: tuple[Origin, ...]
    merge_reason: str | None


async def decompose(
    model: BaseChatModel,
    subject: DecompositionInput,
    snapshot: ClaimPromptSnapshot | None = None,
) -> Verdict[ClaimDecomposition]:
    answer = await ask_claim_judge(
        model, ClaimDecomposition, render_decomposition(subject, snapshot)
    )
    checked = checked_output(
        answer, lambda output: check_decomposition(output, subject), Outcome.DECOMPOSITION_FAILED
    )
    if isinstance(checked, Verdict):
        return checked
    return Verdict(Outcome.JUDGED, checked.empty_reason or "", checked, answer.raw)


async def label_claim(
    model: BaseChatModel, subject: LabelInput, snapshot: ClaimPromptSnapshot | None = None
) -> Verdict[ClaimLabel]:
    answer = await ask_claim_judge(model, ClaimLabel, render_label(subject, snapshot))
    checked = checked_output(answer, lambda output: check_label(output, subject))
    return checked if isinstance(checked, Verdict) else _by_status(checked, answer.raw)


async def cover_claim(
    model: BaseChatModel, subject: CoverageInput, snapshot: ClaimPromptSnapshot | None = None
) -> Verdict[ClaimCoverage]:
    """후보가 빈 산출이면 부르지 않고 판정함·빠짐으로 기록합니다. 이 규칙 판정도 손실률에 셉니다."""
    if subject.is_empty_output():
        return _EMPTY_OUTPUT
    answer = await ask_claim_judge(model, ClaimCoverage, render_coverage(subject, snapshot))
    checked = checked_output(answer, lambda output: check_coverage(output, subject))
    return checked if isinstance(checked, Verdict) else _by_status(checked, answer.raw)


async def judge_relation(
    model: BaseChatModel, subject: RelationInput, snapshot: ClaimPromptSnapshot | None = None
) -> Verdict[RelationValidity]:
    """관계의 정의 버전이 판정자 종류 설명의 버전과 다르면 부르지 않고 입력 불충분으로 기록합니다.

    현재 설명으로 대신하면 옛 정의로 만든 관계를 새 뜻으로 판정합니다. 끝점이 관계 생성 입력에 없던
    명제라 해당 없음으로 빼는 것은 입력을 만드는 쪽이 합니다.
    """
    if not subject.is_current_definition():
        reason = (
            f"관계 정의 버전 {subject.definition_version} 이 지금 정의 {subject.current_version} 와 달라 "
            "판정자 종류 설명이 없습니다"
        )
        return Verdict(Outcome.INSUFFICIENT, reason, None)
    answer = await ask_claim_judge(model, RelationValidity, render_relation(subject, snapshot))
    kinds = (
        snapshot.relation_kinds(subject.family) if snapshot else load_relation_kinds(subject.family)
    )
    rendered = frozenset(kinds)
    checked = checked_output(answer, lambda output: check_relation(output, subject, rendered))
    return checked if isinstance(checked, Verdict) else _by_status(checked, answer.raw)


def is_supported(verdict: Verdict[ClaimLabel]) -> bool:
    """전사가 뒷받침한 주장인가입니다. 기준 주장이면 손실률의 분모에 들 유효 기준 주장입니다."""
    label = verdict.output.label if verdict.output is not None else None
    return verdict.outcome is Outcome.JUDGED and label is not None and label.is_supported()


def claim_id(source_ids: Iterable[str], text: str) -> str:
    """원천 id 목록(중복 제거·정렬)과 정규화한 주장 문장의 해시입니다.

    정규화는 NFC 와 공백 접기입니다. 항목 순번은 넣지 않습니다 — 항목 하나가 끼어들면 달라집니다.
    """
    normalized = " ".join(unicodedata.normalize("NFC", text).split())
    body = json.dumps([sorted(set(source_ids)), normalized], ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def claims_of(verdict: Verdict[ClaimDecomposition]) -> tuple[Claim, ...]:
    """분해가 판정함일 때의 주장입니다.

    Raises:
        ValueError: 분해 실패입니다. 주장 0개와 구별해 결측으로 세야 해서 빈 튜플로 바꾸지 않습니다.
    """
    if verdict.output is None:
        raise ValueError(f"분해 결과가 없습니다: {verdict.outcome.value} {verdict.reason}")
    return tuple(
        Claim(
            claim_id((origin.source_id for origin in claim.origins), claim.text),
            claim.text,
            claim.kind,
            tuple(claim.origins),
            claim.merge_reason,
        )
        for claim in verdict.output.claims
    )


async def ask_claim_judge[T: BaseModel](
    model: BaseChatModel, schema: type[T], prompt: str
) -> JudgeAnswer[T]:
    """과제 프롬프트 한 벌을 사람 메시지 하나로 보냅니다. 과제 지시는 프롬프트 파일 안에 있습니다."""
    return await ask_judge(model, schema, [HumanMessage(prompt)])


def checked_output[T: BaseModel](
    answer: JudgeAnswer[T],
    problems: Callable[[T], tuple[str, ...]],
    failed: Outcome = Outcome.JUDGE_FAILED,
) -> T | Verdict[T]:
    """형식과 필드 간 검사를 통과한 답이거나, 못 통과했으면 `failed` 와 사유를 담은 결과입니다."""
    if answer.output is None:
        return Verdict(failed, answer.error, None, answer.raw)
    if found := problems(answer.output):
        return Verdict(failed, "; ".join(found), None, answer.raw)
    return answer.output


def _by_status[T: (ClaimLabel, ClaimCoverage, RelationValidity)](
    output: T, raw: dict[str, Any] | None
) -> Verdict[T]:
    return Verdict(Outcome(output.status.value), output.reason, output, raw)


_EMPTY_OUTPUT_REASON = "후보가 빈 산출이라 판정자를 부르지 않고 빠짐으로 기록했습니다"

_EMPTY_OUTPUT = Verdict(
    Outcome.JUDGED,
    _EMPTY_OUTPUT_REASON,
    ClaimCoverage(
        reason=_EMPTY_OUTPUT_REASON,
        status=JudgedStatus.JUDGED,
        label=CoverageLabel.MISSING,
        sentence_numbers=[],
    ),
)
