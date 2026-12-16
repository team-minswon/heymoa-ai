from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["UtteranceDto"]


@dataclass(frozen=True, slots=True)
class UtteranceDto:
    """전사의 한 줄입니다. 앞 맥락, 이번 발화, 명제의 근거가 모두 이 모양입니다."""

    segment_id: Tsid
    sequence: int
    text: str
    started_at_ms: int | None
