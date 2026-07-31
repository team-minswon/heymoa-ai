"""분석 한 번의 실행 맥락. 요청마다 바뀌는 것이 여기로 옵니다.

그래프는 기동 때 한 번 컴파일되니, 노드 클로저에 담으면 실행끼리 섞입니다.
"""

from dataclasses import dataclass, field

from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AnalysisContext"]


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """실행마다 새로 만듭니다."""

    run_key: str
    """로그와 trace를 잇는 열쇠입니다."""

    metrics: TurnMetrics
    """노드가 지표에 닿는 길입니다. 수명은 `measure()`가 갖습니다."""

    attempts: dict[str, int] = field(default_factory=dict)
    """섹션 키 → 부른 횟수. 안 세면 재시도가 늘어도 예산만 조용히 넘깁니다."""
