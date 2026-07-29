from dataclasses import dataclass, field
from enum import StrEnum

__all__ = ["DiscardReason", "Transcript", "TranscriptSegment"]


class DiscardReason(StrEnum):
    BLANK_TEXT = "blank_text"
    NEGATIVE_OFFSET = "negative_offset"
    REVERSED_SPAN = "reversed_span"


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None

    @property
    def discard_reason(self) -> DiscardReason | None:
        if not self.text.strip():
            return DiscardReason.BLANK_TEXT
        if self.start_ms < 0 or self.end_ms < 0:
            return DiscardReason.NEGATIVE_OFFSET
        if self.end_ms < self.start_ms:
            return DiscardReason.REVERSED_SPAN
        return None

    @property
    def usable(self) -> bool:
        return self.discard_reason is None


@dataclass(frozen=True, slots=True)
class Transcript:
    segments: tuple[TranscriptSegment, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        # 화자가 겹치는 구간은 입력 순서가 흔들립니다. 거절하지 않고 세웁니다.
        ordered = tuple(sorted(self.segments, key=lambda s: (s.start_ms, s.end_ms)))
        if ordered != self.segments:
            object.__setattr__(self, "segments", ordered)
