"""분석 한 번의 실행 맥락.

그래프는 기동 때 한 번 컴파일되고 요청마다 다시 안 만듭니다. 그래서 **요청마다 바뀌는
것은 여기로 옵니다.** 노드 클로저에 담으면 실행끼리 섞입니다.
"""

from dataclasses import dataclass, field

from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AnalysisContext"]


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """실행마다 새로 만듭니다."""

    run_key: str
    """로그와 trace를 잇는 열쇠입니다. 없으면 trace가 익명 실행 더미가 됩니다."""

    metrics: TurnMetrics
    """이 실행의 계측입니다. **노드가 지표를 받는 길이 이것뿐입니다.**

    수명은 `measure()`가 갖습니다. 여기서 만들면 끝을 부르는 자리가 다시 흩어집니다.
    """

    attempts: dict[str, int] = field(default_factory=dict)
    """섹션 키 → 부른 횟수. **재시도가 늘고 있다는 것을 보려면 세야 합니다.**

    안 세면 조용히 예산만 넘깁니다. 무엇이 흔들리는지(모델·프롬프트·전사 길이)를
    가리는 첫 단서입니다.

    `frozen`인데 담을 수 있는 이유는 dict 자체를 바꾸지 않고 안에 넣기 때문입니다.
    """
