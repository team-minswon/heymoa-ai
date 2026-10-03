from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.result import (
    EvaluationAxis,
    EvaluationDraftsDto,
    EvaluationObservationDto,
    EvaluationResultDto,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "KIND_PREFIXES",
    "REJECTED_BY_SCHEMA",
    "DroppedObservation",
    "EvaluationRejectedError",
    "EvaluationScreening",
    "ObservationDrop",
    "label_of",
    "proposal_tables",
    "resolve_citations",
    "resolve_label",
    "resolve_slot",
    "screen_evaluation",
]

REJECTED_BY_SCHEMA = "출력 스키마를 어긴 항목입니다"
"""어댑터가 항목 하나씩 읽다 버린 것의 사유입니다. 선별들이 같은 문장으로 셉니다."""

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

글자 하나로 종류를 가르므로 새 종류가 생기면 여기 한 글자를 더합니다.
"""

_KIND_BY_PREFIX = {prefix: kind for kind, prefix in KIND_PREFIXES.items()}


def proposal_tables(
    inputs: MeetingInputDto,
) -> dict[ProposalKind, OrdinalTable[ProposalReferenceDto]]:
    """종류마다 하나씩, 원본 순서대로 매긴 명제 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
    tables = {
        kind: OrdinalTable[ProposalReferenceDto](prefix=prefix)
        for kind, prefix in KIND_PREFIXES.items()
    }
    for item in inputs.proposals:
        tables[item.kind].add_item(item.reference)
    return tables


def label_of(inputs: MeetingInputDto, reference: ProposalReferenceDto) -> str:
    kind = next(item.kind for item in inputs.proposals if item.reference == reference)
    return proposal_tables(inputs)[kind].label_of(reference)


def resolve_label(inputs: MeetingInputDto, label: str) -> ProposalReferenceDto:
    """`D1` 같은 라벨을 입력의 명제 참조로 되돌립니다. 종류 글자가 표를 고르고 번호가 항목을 고릅니다.

    Raises:
        ValueError: 종류 글자가 없거나 그 표에 없는 번호일 때.
    """
    kind = _KIND_BY_PREFIX.get(label[:1].upper()) if label else None
    if kind is None:
        raise ValueError("명제 라벨은 종류 글자로 시작해야 합니다")
    table = proposal_tables(inputs)[kind]
    found = table.item_at(label)
    if found is None:
        # 라벨은 모델이 지은 글자라 로그 한 줄을 넘지 않게 자릅니다.
        raise ValueError(f"명제 {label[:12]} 이 모델 입력에 없습니다({kind} {len(table)}개)")
    return found


def resolve_slot(inputs: MeetingInputDto, kind: ProposalKind, number: int) -> ProposalReferenceDto:
    """종류가 정해진 칸의 번호를 그 종류 표에서 되돌립니다. 다른 종류의 명제는 여기로 못 옵니다."""
    return proposal_tables(inputs)[kind].require_item(number, "명제")


def resolve_citations(inputs: MeetingInputDto, numbers: tuple[int, ...]) -> tuple[Tsid, ...]:
    """같은 번호를 두 번 낸 것은 한 번으로 합칩니다. server 가 근거 중복을 콜백 전체의 계약 위반으로 거절합니다."""
    table = inputs.utterance_numbers()
    return tuple(dict.fromkeys(table.require_item(number, "근거") for number in numbers))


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
    result: EvaluationResultDto
    dropped: tuple[DroppedObservation, ...]


def screen_evaluation(inputs: MeetingInputDto, drafts: EvaluationDraftsDto) -> EvaluationScreening:
    """라벨·번호 그대로의 관찰을 입력의 참조로 해석하고, 관찰 하나 단위로 받거나 버립니다.

    표 밖 라벨·없는 근거 번호·빈 관찰·근거 없는 관찰은 그 관찰만 버립니다. 관찰을 다 버려 평가 불가
    사유도 없으면 `EvaluationResultDto` 가 올리는 오류로 영역이 실패합니다 — 빈 평가를 성공으로 세지 않습니다.

    Raises:
        EvaluationRejectedError: 남은 관찰과 평가 불가 사유가 평가 결과의 규칙을 어길 때.
    """
    dropped = [
        DroppedObservation(None, ObservationDrop.SCHEMA, REJECTED_BY_SCHEMA)
        for _ in range(drafts.rejected)
    ]
    kept: list[EvaluationObservationDto] = []
    for draft in drafts.observations:
        try:
            proposals = tuple(resolve_label(inputs, label) for label in draft.proposals)
            citations = resolve_citations(inputs, draft.citations)
        except ValueError as error:
            dropped.append(DroppedObservation(draft.axis, ObservationDrop.REFERENCE, str(error)))
            continue
        try:
            kept.append(
                EvaluationObservationDto(
                    draft.axis, draft.observation, draft.suggestion, proposals, citations
                )
            )
        except ValueError as error:
            dropped.append(DroppedObservation(draft.axis, ObservationDrop.CONTENT, str(error)))
    try:
        result = EvaluationResultDto(
            tuple(kept), drafts.scope, drafts.criteria, drafts.unavailable_reason
        )
    except ValueError as error:
        # 걸린 규칙의 위치가 실패 로그에 남도록 원래 자리의 traceback 을 잇습니다.
        rejected = EvaluationRejectedError(str(error), tuple(dropped))
        raise rejected.with_traceback(error.__traceback__) from error
    return EvaluationScreening(result, tuple(dropped))
