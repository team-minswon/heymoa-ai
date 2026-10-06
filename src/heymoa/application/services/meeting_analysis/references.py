from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "KIND_PREFIXES",
    "REJECTED_BY_SCHEMA",
    "proposal_tables",
    "resolve_citations",
    "resolve_label",
    "resolve_slot",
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
