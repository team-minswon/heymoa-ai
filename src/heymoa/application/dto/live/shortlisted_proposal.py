from dataclasses import dataclass

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.domain.value_objects.proposal import SelectionChannel

__all__ = ["ShortlistedProposalDto"]


@dataclass(frozen=True, slots=True)
class ShortlistedProposalDto:
    """이번 발화와 관련 있어 모델에게 보이기로 고른 명제입니다.

    `said` 는 그 명제가 나온 실제 발화입니다. 다듬은 `content` 와 나란히 보여야 모델이
    "다듬은 문장 대 실제 말" 을 대조합니다 — 정정을 일으킨 발화 60건 중 42건이 content 보다
    원문과 더 닮아 있었습니다.
    """

    proposal: ProposalDto
    channel: SelectionChannel
    """이 명제를 가장 높게 올린 축입니다."""
    said: tuple[UtteranceDto, ...]
