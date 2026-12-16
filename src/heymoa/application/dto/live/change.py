from dataclasses import dataclass

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.citation import CitationDto
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.domain.value_objects.proposals.change import DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["ChangeDto", "ChangeResultDto", "DroppedDto"]


@dataclass(frozen=True, slots=True)
class ChangeResultDto:
    """RESOLVE 가 질문에 답하며 새로 세우는 명제 하나입니다."""

    result_ordinal: int
    kind: ProposalKind
    content: str
    citations: tuple[CitationDto, ...]


@dataclass(frozen=True, slots=True)
class ChangeDto:
    """기존 명제와 모델이 낸 명제를 비교해 나온 원장 변경 하나입니다.

    `operation` 은 `derive_changes` 가 비교로 정합니다.
    """

    output_ordinal: int
    operation: Operation
    target: ProposalDto | None
    """바꾸는 기존 명제입니다. CREATE 만 `None` 입니다."""
    kind: ProposalKind | None
    """CREATE 가 세우는 명제의 종류입니다. 기존 명제를 바꿀 때는 `None` 입니다."""
    content: str | None
    citations: tuple[CitationDto, ...]
    results: tuple[ChangeResultDto, ...] = ()
    """RESOLVE 만 씁니다. 같은 질문에 답하는 명제들을 한 변경으로 묶습니다."""


@dataclass(frozen=True, slots=True)
class DroppedDto:
    """계약을 어겨 버린 모델 출력 하나와 그 사유입니다."""

    output_ordinal: int
    reason: DropReason
    raw: JsonValue
    target_slot: int | None = None
    """겨냥한 기존 명제의 슬롯 번호입니다. 새 명제거나 읽을 수 없으면 `None` 입니다."""
