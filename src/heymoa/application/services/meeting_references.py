import re
from dataclasses import dataclass, replace
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.result import (
    ContextAddition,
    EvaluationAxis,
    EvaluationDrafts,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind

_LEADING_LABEL = re.compile(r"\s*\[?([A-Za-z]\d+)\b")
"""모델이 라벨 뒤에 종류 이름이나 설명을 붙여 써도(`D1(결정): …`) 앞의 라벨만 읽습니다."""

__all__ = [
    "KIND_PREFIXES",
    "REJECTED_BY_SCHEMA",
    "DroppedObservation",
    "DroppedRelation",
    "EvaluationRejectedError",
    "EvaluationScreening",
    "ObservationDrop",
    "RelationScreening",
    "label_of",
    "proposal_tables",
    "resolve_citations",
    "resolve_label",
    "resolve_slot",
    "screen_evaluation",
    "screen_relations",
]

REJECTED_BY_SCHEMA = "출력 스키마를 어긴 항목입니다"
"""어댑터가 항목 하나씩 읽다 버린 것의 사유입니다. 세 선별이 같은 문장으로 셉니다."""

KIND_PREFIXES: dict[ProposalKind, str] = {
    ProposalKind.AGENDA: "A",
    ProposalKind.DECISION: "D",
    ProposalKind.ACTION_ITEM: "T",
    ProposalKind.ISSUE: "I",
    ProposalKind.QUESTION: "Q",
    ProposalKind.STATUS_REPORT: "S",
    ProposalKind.INSIGHT: "N",
}
"""모델이 보는 명제 라벨의 종류 글자입니다. 종류마다 표가 따로라 `D1` 은 결정, `T1` 은 할 일입니다.

관계 출력이 종류별 칸을 채우는 구조라, 라벨의 글자가 곧 그 칸에 들어갈 수 있는 종류입니다.
글자 하나로 종류를 가르므로 새 종류가 생기면 여기 한 글자를 더합니다.
"""

_KIND_BY_PREFIX = {prefix: kind for kind, prefix in KIND_PREFIXES.items()}


def proposal_tables(inputs: MeetingInput) -> dict[ProposalKind, OrdinalTable[ProposalReference]]:
    """종류마다 하나씩, 원본 순서대로 매긴 명제 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
    tables = {
        kind: OrdinalTable[ProposalReference](prefix=prefix)
        for kind, prefix in KIND_PREFIXES.items()
    }
    for item in inputs.proposals:
        tables[item.kind].add_item(item.reference)
    return tables


def label_of(inputs: MeetingInput, reference: ProposalReference) -> str:
    kind = next(item.kind for item in inputs.proposals if item.reference == reference)
    return proposal_tables(inputs)[kind].label_of(reference)


def resolve_label(inputs: MeetingInput, label: str) -> ProposalReference:
    """`D1` 같은 라벨을 입력의 명제 참조로 되돌립니다. 종류 글자가 표를 고르고 번호가 항목을 고릅니다.

    Raises:
        ValueError: 종류 글자가 없거나 그 표에 없는 번호일 때.
    """
    if found_label := _LEADING_LABEL.match(label):
        label = found_label.group(1)
    kind = _KIND_BY_PREFIX.get(label[:1].upper()) if label else None
    if kind is None:
        raise ValueError("명제 라벨은 종류 글자로 시작해야 합니다")
    table = proposal_tables(inputs)[kind]
    found = table.item_at(label)
    if found is None:
        # 라벨은 모델이 지은 글자라 로그 한 줄을 넘지 않게 자릅니다.
        raise ValueError(f"명제 {label[:12]} 이 모델 입력에 없습니다({kind} {len(table)}개)")
    return found


def resolve_slot(inputs: MeetingInput, kind: ProposalKind, number: int) -> ProposalReference:
    """종류가 정해진 칸의 번호를 그 종류 표에서 되돌립니다. 다른 종류의 명제는 여기로 못 옵니다."""
    return proposal_tables(inputs)[kind].require_item(number, "명제")


def resolve_citations(inputs: MeetingInput, numbers: tuple[int, ...]) -> tuple[Tsid, ...]:
    """같은 번호를 두 번 낸 것은 한 번으로 합칩니다. server 가 근거 중복을 콜백 전체의 계약 위반으로 거절합니다."""
    table = inputs.utterance_numbers()
    return tuple(dict.fromkeys(table.require_item(number, "근거") for number in numbers))


@dataclass(frozen=True, slots=True)
class DroppedRelation:
    """모델이 낸 관계 중 규칙에 맞지 않아 버린 하나입니다. 조용히 사라지지 않고 사유로 남깁니다."""

    kind: MeetingRelationKind | None
    """맥락 설명을 버렸으면 `None` 입니다."""
    reason: str


@dataclass(frozen=True, slots=True)
class RelationScreening:
    result: RelationResult
    merged: int
    """같은 관계가 두 번 와서 하나로 합친 수입니다. 판단이 갈렸으면 UNCERTAIN 으로 남습니다."""
    dropped: tuple[DroppedRelation, ...]


def screen_relations(inputs: MeetingInput, drafts: RelationDrafts) -> RelationScreening:
    """라벨 그대로의 초안을 입력의 참조로 해석하고, 관계 하나 단위로 받거나 버립니다.

    출력 구조가 종류·방향을 정하므로 남는 것은 해석과 셋뿐입니다 — 표 밖 라벨·없는 근거 번호·
    근거 없는 제안처럼 관계 값을 만들 수 없는 것, 철회한 명제를 끝점으로 쓴 것, (여러 종류를
    받는 칸에) 정의가 허용하지 않는 종류가 온 것은 그 관계만 사유와 함께 버립니다. 같은 관계를
    두 번 내면 하나로 합치고 판단이 갈렸으면 UNCERTAIN 으로 둡니다. 관계 하나 때문에 영역 전체를
    버리지 않습니다(APP-579). 영역이 실패하는 것은 출력이 스키마로 안 읽힐 때뿐입니다.
    """
    proposals: dict[ProposalReference, MeetingProposal] = {
        item.reference: item for item in inputs.proposals
    }
    kept: dict[
        tuple[ProposalReference, ProposalReference, MeetingRelationKind], MeetingRelation
    ] = {}
    merged = 0
    dropped = [DroppedRelation(kind, REJECTED_BY_SCHEMA) for kind in drafts.rejected]
    for draft in drafts.relations:
        try:
            relation = MeetingRelation(
                resolve_label(inputs, draft.source),
                resolve_label(inputs, draft.target),
                draft.kind,
                draft.judgment,
                draft.reason,
                resolve_citations(inputs, draft.citations),
            )
        except ValueError as error:
            dropped.append(DroppedRelation(draft.kind, str(error)))
            continue
        source, target = proposals[relation.source], proposals[relation.target]
        if any(
            isinstance(item, MeetingProposal) and item.close_reason is CloseReason.RETRACTED
            for item in (source, target)
        ):
            dropped.append(DroppedRelation(relation.kind, "철회한 명제를 끝점으로 썼습니다"))
            continue
        if not relation.kind.accepts(source.kind, target.kind):
            dropped.append(
                DroppedRelation(
                    relation.kind, f"{source.kind}→{target.kind} 는 정의가 허용하지 않는 종류입니다"
                )
            )
            continue
        key = (relation.source, relation.target, relation.kind)
        if key in kept:
            kept[key] = _merge(kept[key], relation)
            merged += 1
            continue
        kept[key] = relation
    contexts: list[ContextAddition] = []
    for context in drafts.contexts:
        try:
            contexts.append(
                ContextAddition(
                    resolve_label(inputs, context.proposal),
                    context.explanation,
                    resolve_citations(inputs, context.citations),
                    context.judgment,
                )
            )
        except ValueError as error:
            dropped.append(DroppedRelation(None, str(error)))
    return RelationScreening(
        RelationResult(tuple(contexts), tuple(kept.values())), merged, tuple(dropped)
    )


def _merge(first: MeetingRelation, second: MeetingRelation) -> MeetingRelation:
    if first == second:
        return first
    judgment = first.judgment if first.judgment is second.judgment else RelationJudgment.UNCERTAIN
    citations = tuple(dict.fromkeys((*first.citations, *second.citations)))
    return replace(first, judgment=judgment, citations=citations)


class ObservationDrop(StrEnum):
    """평가 관찰을 버린 갈래입니다. 지표가 이것으로 셉니다. 사유 문장은 모델이 지은 라벨을 담을 수 있습니다."""

    SCHEMA = "schema"
    """출력 스키마를 어겼습니다."""
    REFERENCE = "reference"
    """명제 라벨이나 근거 번호가 입력에 없습니다."""
    CONTENT = "content"
    """관찰·제안이 비었거나 근거가 없습니다."""


@dataclass(frozen=True, slots=True)
class DroppedObservation:
    """모델이 낸 평가 관찰 중 되돌리지 못하거나 규칙에 맞지 않아 버린 하나입니다."""

    axis: EvaluationAxis | None
    """스키마를 어겨 축을 읽지 못했으면 `None` 입니다."""
    code: ObservationDrop
    reason: str


class EvaluationRejectedError(ValueError):
    """남은 관찰로 평가 결과가 서지 않았습니다. 버린 관찰을 실어 영역이 실패해도 관측에 남게 합니다."""

    def __init__(self, message: str, dropped: tuple[DroppedObservation, ...]) -> None:
        super().__init__(message)
        self.dropped = dropped


@dataclass(frozen=True, slots=True)
class EvaluationScreening:
    result: EvaluationResult
    dropped: tuple[DroppedObservation, ...]


def screen_evaluation(inputs: MeetingInput, drafts: EvaluationDrafts) -> EvaluationScreening:
    """라벨·번호 그대로의 관찰을 입력의 참조로 해석하고, 관찰 하나 단위로 받거나 버립니다.

    표 밖 라벨·없는 근거 번호·빈 관찰·근거 없는 관찰은 그 관찰만 버립니다. 관찰을 다 버려 평가 불가
    사유도 없으면 `EvaluationResult` 가 올리는 오류로 영역이 실패합니다 — 빈 평가를 성공으로 세지 않습니다.

    Raises:
        EvaluationRejectedError: 남은 관찰과 평가 불가 사유가 평가 결과의 규칙을 어길 때.
    """
    dropped = [
        DroppedObservation(None, ObservationDrop.SCHEMA, REJECTED_BY_SCHEMA)
        for _ in range(drafts.rejected)
    ]
    kept: list[EvaluationObservation] = []
    for draft in drafts.observations:
        try:
            proposals = tuple(resolve_label(inputs, label) for label in draft.proposals)
            citations = resolve_citations(inputs, draft.citations)
        except ValueError as error:
            dropped.append(DroppedObservation(draft.axis, ObservationDrop.REFERENCE, str(error)))
            continue
        try:
            kept.append(
                EvaluationObservation(
                    draft.axis, draft.observation, draft.suggestion, proposals, citations
                )
            )
        except ValueError as error:
            dropped.append(DroppedObservation(draft.axis, ObservationDrop.CONTENT, str(error)))
    try:
        result = EvaluationResult(
            tuple(kept), drafts.scope, drafts.criteria, drafts.unavailable_reason
        )
    except ValueError as error:
        # 걸린 규칙의 위치가 실패 로그에 남도록 원래 자리의 traceback 을 잇습니다.
        rejected = EvaluationRejectedError(str(error), tuple(dropped))
        raise rejected.with_traceback(error.__traceback__) from error
    return EvaluationScreening(result, tuple(dropped))
