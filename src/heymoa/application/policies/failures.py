"""실패를 계약이 정한 코드로 분류합니다."""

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
    TurnTimedOutError,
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
"""heymoa-server 의 내부 조회에서 맥락을 받지 못했습니다."""

DRAINING = "DRAINING"
"""종료 중이라 새 턴을 받지 않습니다."""

SERVICE_RESTARTING = "SERVICE_RESTARTING"
"""종료 중 드레인 상한을 넘겨 도는 턴을 멈췄습니다."""

CAPACITY = "CAPACITY"
"""동시 턴 자리가 다 찼습니다."""

TITLE_UNAVAILABLE = "TITLE_UNAVAILABLE"
"""채팅 제목을 짓지 못했습니다."""

INTERNAL = "INTERNAL"
"""모델도 맥락도 아닌 우리 쪽 실패입니다."""

_CODES: tuple[tuple[type[DomainError], str], ...] = (
    (AnalysisTimeoutError, TIMEOUT),
    (AnalysisFailedError, LLM_PROVIDER_ERROR),
    (LlmStalledError, TIMEOUT),
    (TurnTimedOutError, TIMEOUT),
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
