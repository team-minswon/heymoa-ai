from dataclasses import dataclass

from heymoa.domain.value_objects.transcript_segment import TranscriptSegmentVo

__all__ = ["TranscriptUnitVo"]


@dataclass(frozen=True, slots=True)
class TranscriptUnitVo:
    """전사를 찾아볼 수 있는 단위로 자른 한 조각입니다."""

    segments: tuple[TranscriptSegmentVo, ...]

    def __post_init__(self) -> None:
        if not self.segments:
            raise ValueError("빈 조각은 만들 수 없습니다")

    @property
    def text(self) -> str:
        return " ".join(segment.text for segment in self.segments)

    @property
    def start_ms(self) -> int:
        return self.segments[0].start_ms
