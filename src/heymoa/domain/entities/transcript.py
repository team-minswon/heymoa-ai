from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.domain.value_objects.transcript_segment import TranscriptSegmentVo
from heymoa.domain.value_objects.transcript_unit import TranscriptUnitVo

__all__ = ["Transcript", "TranscriptSegmentVo"]


@dataclass(frozen=True, slots=True)
class Transcript:
    segments: tuple[TranscriptSegmentVo, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)
    speaker_state: SpeakerState = SpeakerState.NONE
    """화자 정보가 얼마나 실렸는지입니다. 담당자를 뽑아도 되는지가 여기서 갈립니다.

    **세그먼트를 보고 유도하지 않습니다.** `speaker`가 `"화자 B"`인지 `"김민수"`인지를
    문자열로 판정하면 「화자」로 시작하는 실명에서 틀립니다. 보내는 쪽이 말해 줍니다.
    """

    def __post_init__(self) -> None:
        # 화자가 겹치는 구간은 입력 순서가 흔들립니다. 거절하지 않고 세웁니다.
        object.__setattr__(
            self, "segments", tuple(sorted(self.segments, key=lambda s: (s.start_ms, s.end_ms)))
        )
        object.__setattr__(self, "participants", tuple(self.participants))

    def chunks(
        self, *, max_size: int, measure: Callable[[str], int]
    ) -> tuple[TranscriptUnitVo, ...]:
        """발화 하나는 문장 하나여서 그대로는 찾아지지 않습니다. 한 화제쯤 되는
        덩어리로 모아야 "그 얘기 언제 나왔지"에 답할 수 있습니다."""
        return tuple(TranscriptUnitVo(group) for group in self._grouped(max_size, measure))

    def _grouped(
        self, max_size: int, measure: Callable[[str], int]
    ) -> Iterator[tuple[TranscriptSegmentVo, ...]]:
        # 이어 붙인 결과를 잽니다. 발화 크기만 더하면 사이에 들어가는 빈칸이 빠져서
        # 한도를 넘긴 조각이 나옵니다.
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
            # 혼자 한도를 넘는 발화는 자르지 않습니다. 자르면 문장이 반토막 납니다.
            group.append(segment)
            used += size
        if group:
            yield tuple(group)
