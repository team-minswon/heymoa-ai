__all__ = [
    "ABORTED",
    "ANALYSIS",
    "ASSEMBLE",
    "CHAT",
    "CONTEXT_FETCH",
    "ERROR",
    "MODEL",
    "NONE",
    "OK",
    "REPAIR",
    "SEQUENCE_LIMIT",
    "TOOL",
]

CHAT = "chat"
ANALYSIS = "analysis"
"""채팅과 분석이 한 곳에 쌓입니다. 이 값으로 갈라 봅니다."""

OK = "ok"
ERROR = "error"
ABORTED = "aborted"
"""기본값입니다. 끝을 못 보고 닫혔으면 그게 사실입니다. 끊고 간 턴을 `ok`로 세지 않습니다."""

CONTEXT_FETCH = "context_fetch"
ASSEMBLE = "assemble"
MODEL = "model"
REPAIR = "repair"
TOOL = "tool"
"""단계 이름이 로그 필드 이름이 됩니다. `context_fetch`는 `context_fetch_ms`로 나갑니다.

늘릴 때는 이름 하나를 더하고 그 구간을 `stage()`로 감쌉니다.
"""

NONE = "없음"
"""아직 안 나온 값입니다. 0으로 남기면 "즉시"로 읽혀서 분포가 거짓말을 합니다."""

SEQUENCE_LIMIT = 12
"""로그 한 줄에 적는 도구 이름의 수입니다. 나머지는 `+N`으로 접습니다."""
