from dataclasses import dataclass

from heymoa.application.dto.live.utterance import Utterance
from heymoa.domain.value_objects.live_context import EvidenceRole

__all__ = ["Citation"]


@dataclass(frozen=True, slots=True)
class Citation:
    """명제가 가리키는 발화 하나와, 그 발화가 명제에 대해 무엇을 하는지입니다."""

    utterance: Utterance
    role: EvidenceRole
