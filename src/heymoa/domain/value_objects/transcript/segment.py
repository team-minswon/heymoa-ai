from dataclasses import dataclass

from tsidpy import TSID

from heymoa.domain.value_objects.transcript.discard_reason import DiscardReason

__all__ = ["TranscriptSegmentVo"]


@dataclass(frozen=True, slots=True)
class TranscriptSegmentVo:
    segment_id: TSID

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
