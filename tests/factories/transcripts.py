"""전사와 분석 결과. 도메인·application·infrastructure·presentation이 같이 씁니다.

**기본값이 곧 "정상적인 것"입니다.** 테스트는 자기가 흔드는 축만 인자로 줍니다.
그래야 무엇을 보는 테스트인지가 인자에 드러납니다.
"""

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment

__all__ = ["EMPTY", "RESULT", "SPOKEN", "result", "segment", "transcript"]

SPOKEN = "배포 스크립트 고치자"

SEGMENT_MS = 1000
"""한 발화가 차지하는 시각 폭입니다. 겹치지 않게만 두면 됩니다."""


def segment(text: str = SPOKEN, start_ms: int = 0, end_ms: int | None = None) -> TranscriptSegment:
    return TranscriptSegment(
        text=text, start_ms=start_ms, end_ms=start_ms + SEGMENT_MS if end_ms is None else end_ms
    )


def transcript(*texts: str, language: str | None = None) -> Transcript:
    """발화를 순서대로 놓습니다. 안 주면 두 줄짜리입니다."""
    lines = texts or (SPOKEN, "네 제가 하겠습니다")
    return Transcript(
        segments=tuple(segment(text, i * SEGMENT_MS) for i, text in enumerate(lines)),
        language=language,
    )


EMPTY = Transcript(segments=())
"""발화가 하나도 없는 전사입니다. 전부 못 쓰는 것과 다릅니다."""


def result(**sections: str) -> AnalysisResult:
    """안 준 섹션은 없는 것입니다. 빈 문자열과 다릅니다."""
    return AnalysisResult(sections=dict(sections))


RESULT = result(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정",
    insights="- 배포가 수동이다",
)
"""섹션 셋이 다 찬 정상 결과입니다."""
