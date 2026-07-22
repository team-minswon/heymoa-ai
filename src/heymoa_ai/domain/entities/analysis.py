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
    segments: tuple[TranscriptSegment, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)

    def to_markdown(self) -> str:
        return "\n".join(f"{s.speaker}: {s.text}" if s.speaker else s.text for s in self.segments)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """셋 다 markdown 문자열입니다. 계약이 그렇게 정했고 server는 파싱하지 않습니다."""

    overview: str
    action_items: str = ""
    insights: str = ""
