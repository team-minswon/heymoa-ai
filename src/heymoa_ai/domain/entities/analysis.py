"""전사와 분석 결과. 외부 의존 0 — 여기가 가장 안쪽이다."""

from dataclasses import dataclass, field

__all__ = ["ActionItem", "AnalysisResult", "Insight", "Transcript", "TranscriptSegment"]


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
class ActionItem:
    """회의에서 나온 실행 항목. 담당자는 전사에서 분명할 때만 채운다."""

    content: str
    assignee: str | None = None


@dataclass(frozen=True, slots=True)
class Insight:
    """나중에 다시 볼 가치가 있는 것 — 드러난 문제, 리스크, 결정의 근거."""

    content: str


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """분석 결과를 구조로 갖는다.

    heymoa-server로 나갈 때는 markdown 문자열로 렌더된다. 계약이 그렇게 정했다.
    구조를 여기 두는 이유는 항목 단위로 평가하고 검증할 수 있어야 해서다 —
    markdown 덩어리 하나만 있으면 "할 일이 몇 개 나왔나"를 셀 수 없다.
    """

    overview: str
    action_items: tuple[ActionItem, ...] = ()
    insights: tuple[Insight, ...] = ()
