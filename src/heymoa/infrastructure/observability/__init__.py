"""로그·trace·지표.

바깥에서 쓰는 것은 둘입니다. 기동 때 `configure`, 실행마다 `measure` 입니다.

`TurnMetrics`를 직접 만들지 마세요. 마무리를 `measure`가 갖고 있어서, 직접 만들면 그
실행이 지표에 안 남습니다.
"""

from heymoa.infrastructure.observability.logging import configure
from heymoa.infrastructure.observability.metrics import TurnMetrics, measure
from heymoa.infrastructure.observability.metrics.names import (
    ABORTED,
    ANALYSIS,
    ASSEMBLE,
    CHAT,
    CONTEXT_FETCH,
    ERROR,
    MODEL,
    OK,
    REPAIR,
    SEQUENCE_LIMIT,
    TOOL,
)

__all__ = [
    "ABORTED",
    "ANALYSIS",
    "ASSEMBLE",
    "CHAT",
    "CONTEXT_FETCH",
    "ERROR",
    "MODEL",
    "OK",
    "REPAIR",
    "SEQUENCE_LIMIT",
    "TOOL",
    "TurnMetrics",
    "configure",
    "measure",
]
