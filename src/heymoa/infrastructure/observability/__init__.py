"""로그·trace·지표. **관측이 본 기능을 끊지 않는 것이 이 폴더의 유일한 규칙입니다.**

바깥에서 쓰는 것은 넷입니다. 기동 때 `configure`와 `build_callback_factory`, 실행마다
`measure`, 종료 때 `flush`입니다. 나머지는 이 폴더 안의 사정입니다.

`TurnMetrics`를 직접 만들지 마세요. `measure`가 끝을 책임지는 자리이고, 직접 만들면
그 실행이 지표에 안 남습니다.
"""

from heymoa.infrastructure.observability.logging import configure
from heymoa.infrastructure.observability.metrics import (
    ABORTED,
    ANALYSIS,
    ASSEMBLE,
    CHAT,
    CONTEXT_FETCH,
    ERROR,
    MODEL,
    OK,
    TurnMetrics,
    measure,
)
from heymoa.infrastructure.observability.tracing import Callbacks, build_callback_factory, flush

__all__ = [
    "ABORTED",
    "ANALYSIS",
    "ASSEMBLE",
    "CHAT",
    "CONTEXT_FETCH",
    "ERROR",
    "MODEL",
    "OK",
    "Callbacks",
    "TurnMetrics",
    "build_callback_factory",
    "configure",
    "flush",
    "measure",
]
