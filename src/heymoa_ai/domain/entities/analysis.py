from dataclasses import dataclass, field

__all__ = ["AnalysisResult", "Transcript", "TranscriptSegment"]


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


@dataclass(frozen=True, slots=True)
class Transcript:
    """**세그먼트를 시작 시각 순으로 세워서 갖습니다.** 어떻게 만들어도 그렇습니다.

    순서가 어긋난 채 넘기면 LLM이 뒤섞인 대화를 읽습니다. 거절하지 않고 세우는 이유는
    화자가 겹치는 구간에서 순서가 흔들리는 것이 정상이기 때문입니다.
    """

    segments: tuple[TranscriptSegment, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.segments, key=lambda s: (s.start_ms, s.end_ms)))
        if ordered != self.segments:
            object.__setattr__(self, "segments", ordered)

    def to_markdown(self) -> str:
        return "\n".join(f"{s.speaker}: {s.text}" if s.speaker else s.text for s in self.segments)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """셋 다 markdown 문자열입니다. 계약이 그렇게 정했고 server는 파싱하지 않습니다."""

    overview: str
    action_items: str = ""
    insights: str = ""
