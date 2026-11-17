from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from heymoa.domain.value_objects.transcript.segment import TranscriptSegmentVo
from heymoa.domain.value_objects.transcript.speaker_state import SpeakerState
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo

__all__ = ["Transcript", "TranscriptSegmentVo"]


@dataclass(frozen=True, slots=True)
class Transcript:
    segments: tuple[TranscriptSegmentVo, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)
    speaker_state: SpeakerState = SpeakerState.NONE
    """화자 정보가 얼마나 실렸는지 나타냅니다. 보내는 쪽이 정합니다."""

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "segments", tuple(sorted(self.segments, key=lambda s: (s.start_ms, s.end_ms)))
        )
        object.__setattr__(self, "participants", tuple(self.participants))

    def chunks(
        self, *, max_size: int, measure: Callable[[str], int]
    ) -> tuple[TranscriptUnitVo, ...]:
        """시간 순 발화를 크기 상한까지 이어 붙여 덩어리로 나눕니다.

        Args:
            max_size: 발화를 더 붙이지 않는 크기입니다. 단위는 `measure` 를 따르고, 발화 하나가 이보다 길면 그 발화만으로 한 덩어리가 됩니다.
            measure: 문자열 크기를 재는 함수입니다.
        """
        return tuple(TranscriptUnitVo(group) for group in self._grouped(max_size, measure))

    def _grouped(
        self, max_size: int, measure: Callable[[str], int]
    ) -> Iterator[tuple[TranscriptSegmentVo, ...]]:
        joiner = measure(" ")
        group: list[TranscriptSegmentVo] = []
        used = 0
        for segment in self.segments:
            size = measure(segment.text)
            if group and used + joiner + size > max_size:
                yield tuple(group)
                group, used = [], 0
            if group:
                used += joiner
            group.append(segment)
            used += size
        if group:
            yield tuple(group)
