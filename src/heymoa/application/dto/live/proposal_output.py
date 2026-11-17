from dataclasses import dataclass

from heymoa.domain.value_objects.proposals.change import CitationRole
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["CitedLineDto", "ProposalOutputDto"]


@dataclass(frozen=True, slots=True)
class CitedLineDto:
    """모델이 근거로 적은 이번 발화의 줄 번호와 역할입니다."""

    line: int
    role: CitationRole


@dataclass(frozen=True, slots=True)
class ProposalOutputDto:
    """모델이 참이라고 낸 명제 하나입니다. 원장 변경은 기존 명제와 비교해 따로 정합니다."""

    existing: int | None
    """이미 있는 명제와 같은 것이면 그 슬롯 번호, 새 명제면 `None` 입니다."""
    kind: ProposalKind | None
    """새 명제의 종류입니다. 기존 명제를 바꿀 때는 `None` 입니다."""
    content: str | None
    """명제 내용입니다. `None` 이면 기존 내용 그대로입니다."""
    closed: bool
    answers: int | None
    """이 명제가 답하는 질문의 슬롯 번호입니다."""
    citations: tuple[CitedLineDto, ...]
    references: tuple[int, ...] = ()
    """이 명제가 기대는 앞 맥락의 줄 번호입니다. 역할은 늘 REFERENCES 입니다."""
