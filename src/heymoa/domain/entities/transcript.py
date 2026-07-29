from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from heymoa.domain.value_objects.discard_reason import DiscardReason
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk

__all__ = ["Transcript", "TranscriptSegment"]

JOINER = " "
"""한 조각 안에서 발화를 잇는 것입니다."""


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
        object.__setattr__(
            self, "segments", tuple(sorted(self.segments, key=lambda s: (s.start_ms, s.end_ms)))
        )
        object.__setattr__(self, "participants", tuple(self.participants))

    def chunks(
        self, *, max_size: int, measure: Callable[[str], int]
    ) -> tuple[TranscriptChunk, ...]:
        """찾아볼 수 있는 단위로 자릅니다.

        발화 하나는 문장 하나여서 그대로는 찾아지지 않습니다. 한 화제쯤 되는 덩어리로
        모아야 "그 얘기 언제 나왔지"에 답할 수 있습니다.

        `measure`는 크기를 재는 자입니다. 무엇으로 재는지는 부르는 쪽이 정합니다.
        """
        return tuple(
            TranscriptChunk(index=index, text=text, start_ms=start_ms)
            for index, (text, start_ms) in enumerate(self._grouped(max_size, measure))
        )

    def _grouped(
        self, max_size: int, measure: Callable[[str], int]
    ) -> Iterator[tuple[str, int]]:
        # 이어 붙인 결과를 잽니다. 발화 크기만 더하면 사이에 들어가는 빈칸이 빠져서
        # 한도를 넘긴 조각이 나옵니다.
        joiner = measure(JOINER)
        texts: list[str] = []
        used = 0
        start_ms = 0
        for segment in self.segments:
            size = measure(segment.text)
            if texts and used + joiner + size > max_size:
                yield JOINER.join(texts), start_ms
                texts, used = [], 0
            if not texts:
                start_ms = segment.start_ms
            else:
                used += joiner
            # 혼자 한도를 넘는 발화는 자르지 않습니다. 자르면 문장이 반토막 납니다.
            texts.append(segment.text)
            used += size
        if texts:
            yield JOINER.join(texts), start_ms
