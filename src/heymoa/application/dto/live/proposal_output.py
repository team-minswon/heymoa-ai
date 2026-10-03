from dataclasses import dataclass

from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["CitedLineDto", "ProposalOutputDto"]


@dataclass(frozen=True, slots=True)
class CitedLineDto:
    """모델이 근거로 적은 이번 발화의 줄 번호와 역할입니다. 발화로 바꾸는 것은 `ModelInput` 입니다."""

    line: int
    role: CitationRole


@dataclass(frozen=True, slots=True)
class ProposalOutputDto:
    """모델이 낸 명제 하나입니다. **무엇을 하라가 아니라 무엇이 참인가**입니다.

    원장 변경(CREATE·AMEND·CORRECT·RETRACT·RESOLVE·REAFFIRM)은 여기 없습니다. 그것은
    (기존 명제, 이 값) 의 비교로 어댑터가 냅니다. 모델은 연산 이름을 모릅니다.
    """

    existing: int | None
    """이미 있는 명제와 같은 것이면 그 슬롯 번호, 새 명제면 `None` 입니다."""
    kind: ProposalKind | None
    """새 명제의 종류입니다. 기존 명제를 바꿀 때는 그 명제의 종류라 `None` 입니다."""
    content: str | None
    """`None` 이면 내용이 그대로라는 뜻입니다. 재확인이 갈아끼움으로 둔갑하지 않게 하는 장치입니다."""
    closed: bool
    answers: int | None
    """이 명제가 답하는 질문의 슬롯 번호입니다."""
    citations: tuple[CitedLineDto, ...]
    references: tuple[int, ...] = ()
    """이 명제가 기대는 앞 맥락의 줄 번호입니다. 역할은 늘 REFERENCES 라 번호만 있습니다."""
