from dataclasses import dataclass

from heymoa.domain.value_objects.discard_reason import DiscardReason

__all__ = ["TranscriptSegment"]


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    segment_id: str
    """heymoa-server가 발급한 세그먼트 id입니다. 분석 항목의 근거가 이것을 가리킵니다."""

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
