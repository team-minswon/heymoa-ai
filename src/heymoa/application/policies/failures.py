"""실패를 계약이 정한 코드로 분류합니다.

**웹 계층에 두지 않습니다.** 이 표를 읽는 곳이 둘입니다. 채팅은 SSE의 `error` 이벤트로,
분석은 callback 본문으로 내보냅니다. 한쪽에 두면 다른 쪽이 그 계층을 import하거나 표를
한 벌 더 갖게 되고, 그러면 같은 실패가 두 경로에서 다른 코드로 나갑니다.
"""

from heymoa.domain.exceptions import (
    AnalysisFailedError,
    AnalysisTimeoutError,
    ApprovalNotFoundError,
    CapacityError,
    ContextUnavailableError,
    DomainError,
    DrainingError,
    LlmIncompleteError,
    LlmStalledError,
    ServiceRestartingError,
    TitleUnavailableError,
)

__all__ = [
    "CAPACITY",
    "CONTEXT_UNAVAILABLE",
    "DRAINING",
    "INTERNAL",
    "LLM_PROVIDER_ERROR",
    "NOT_FOUND",
    "SERVICE_RESTARTING",
    "TIMEOUT",
    "TITLE_UNAVAILABLE",
    "code_of",
    "failure_codes",
]

NOT_FOUND = "NOT_FOUND"
LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
TIMEOUT = "TIMEOUT"

CONTEXT_UNAVAILABLE = "CONTEXT_UNAVAILABLE"
"""heymoa-server의 내부 조회에서 맥락을 못 받았습니다. 모델 장애와 구분합니다."""

DRAINING = "DRAINING"
"""종료 중이라 새 턴을 안 받습니다. server 는 `UPSTREAM_ERROR` 로 굳힙니다."""

SERVICE_RESTARTING = "SERVICE_RESTARTING"
"""종료 중 드레인 상한을 넘겨 도는 턴을 멈췄습니다. server 는 같은 이름의 실패 코드로 굳힙니다(APP-857)."""

CAPACITY = "CAPACITY"
"""동시 턴 자리가 다 찼습니다. 태스크가 아픈 것이 아니라 바쁜 것이라 server 는 차단기에 안 셉니다."""

TITLE_UNAVAILABLE = "TITLE_UNAVAILABLE"
"""채팅 제목을 짓지 못했습니다. server 는 임시 제목을 그대로 둡니다(APP-1430)."""

INTERNAL = "INTERNAL"
"""모델도 맥락도 아닌 우리 쪽 실패입니다.

모델 장애와 뭉뚱그리면 server 로그에 "AI가 죽었다"로 남아서 코드를 나눈 의미가 없어집니다.
"""

# 좁은 유형이 먼저 걸려야 합니다. 타임아웃이 분석 실패의 하위라서 순서가 뜻을 갖습니다.
_CODES: tuple[tuple[type[DomainError], str], ...] = (
    (AnalysisTimeoutError, TIMEOUT),
    (AnalysisFailedError, LLM_PROVIDER_ERROR),
    (LlmStalledError, TIMEOUT),
    (LlmIncompleteError, LLM_PROVIDER_ERROR),
    (ContextUnavailableError, CONTEXT_UNAVAILABLE),
    (ApprovalNotFoundError, NOT_FOUND),
    (DrainingError, DRAINING),
    (ServiceRestartingError, SERVICE_RESTARTING),
    (CapacityError, CAPACITY),
    (TitleUnavailableError, TITLE_UNAVAILABLE),
)


def failure_codes() -> frozenset[str]:
    return frozenset({INTERNAL, *(code for _, code in _CODES)})


def code_of(exc: BaseException) -> str:
    for kind, code in _CODES:
        if isinstance(exc, kind):
            return code
    return INTERNAL
