from dataclasses import dataclass

from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.domain.value_objects.proposals.change import CitationRole

__all__ = ["CitationDto"]


@dataclass(frozen=True, slots=True)
class CitationDto:
    """명제가 가리키는 발화 하나와 그 발화가 명제에서 맡는 역할입니다."""

    utterance: UtteranceDto
    role: CitationRole
