from dataclasses import dataclass

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.domain.value_objects.proposals.proposal import SelectionChannel

__all__ = ["ShortlistedProposalDto"]


@dataclass(frozen=True, slots=True)
class ShortlistedProposalDto:
    """이번 발화와 관련 있어 모델에게 보여 주기로 고른 명제입니다.

    `said` 는 그 명제가 나온 실제 발화입니다.
    """

    proposal: ProposalDto
    channel: SelectionChannel
    """이 명제를 가장 높게 올린 축입니다."""
    said: tuple[UtteranceDto, ...]
