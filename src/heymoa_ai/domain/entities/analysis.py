from dataclasses import dataclass, field

__all__ = ["ActionItem", "AnalysisResult", "Insight", "Transcript", "TranscriptSegment"]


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
class ActionItem:
    content: str
    assignee: str | None = None


@dataclass(frozen=True, slots=True)
class Insight:
    content: str


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """계약은 markdown 문자열을 받지만 안에서는 구조로 갖는다.

    덩어리 하나로는 항목 수를 셀 수 없어 평가를 붙일 수 없다.
    markdown 변환은 `infrastructure/heymoa_server/schemas.py`가 한다.
    """

    overview: str
    action_items: tuple[ActionItem, ...] = ()
    insights: tuple[Insight, ...] = ()
