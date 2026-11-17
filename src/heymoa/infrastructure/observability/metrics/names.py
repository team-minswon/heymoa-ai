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
"""채팅과 분석을 가르는 지표 값입니다."""

OK = "ok"
ERROR = "error"
ABORTED = "aborted"
"""끝을 보지 못하고 닫힌 실행의 결과입니다. 결과의 기본값입니다."""

CONTEXT_FETCH = "context_fetch"
ASSEMBLE = "assemble"
MODEL = "model"
REPAIR = "repair"
TOOL = "tool"
"""단계 이름입니다. 로그에는 `<단계>_ms` 필드로 나갑니다."""

NONE = "없음"
"""아직 나오지 않은 값의 표기입니다."""

SEQUENCE_LIMIT = 12
"""로그 한 줄에 적는 도구 이름의 수입니다. 나머지는 `+N`으로 접습니다."""
