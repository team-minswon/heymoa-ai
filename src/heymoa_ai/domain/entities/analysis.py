"""전사와 분석 결과. 외부 의존 0 — 여기가 가장 안쪽이다."""

from dataclasses import dataclass, field

__all__ = ["AnalysisResult", "Transcript", "TranscriptSegment"]


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """전사 한 조각. 시간은 세션 시작 기준 밀리초 offset이다."""

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


@dataclass(frozen=True, slots=True)
class Transcript:
    """회의 전사 전체. 세그먼트는 시간순이다."""

    segments: tuple[TranscriptSegment, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)

    def to_markdown(self) -> str:
        """프롬프트에 실을 형태. 화자가 있으면 앞에 붙인다."""
        return "\n".join(f"{s.speaker}: {s.text}" if s.speaker else s.text for s in self.segments)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """계약이 셋 다 markdown 문자열로 정한다. 없으면 빈 문자열이지 빈 배열이 아니다."""

    overview: str
    action_items: str
    insights: str
