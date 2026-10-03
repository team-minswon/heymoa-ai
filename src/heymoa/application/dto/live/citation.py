from dataclasses import dataclass

from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.domain.value_objects.change import CitationRole

__all__ = ["CitationDto"]


@dataclass(frozen=True, slots=True)
class CitationDto:
    """명제가 가리키는 발화 하나와, 그 발화가 명제에 대해 무엇을 하는지입니다."""

    utterance: UtteranceDto
    role: CitationRole
