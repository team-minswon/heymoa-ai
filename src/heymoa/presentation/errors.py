"""도메인 실패를 계약의 `ErrorResponse.code`로 바꾸는 자리입니다."""

from heymoa.domain.exceptions import (
    AnalysisFailedError,
    AnalysisTimeoutError,
    ApprovalNotFoundError,
    ContextUnavailableError,
    DomainError,
)

__all__ = ["INTERNAL", "code_of"]

INTERNAL = "INTERNAL"

# 좁은 유형이 먼저 걸려야 합니다. 타임아웃이 분석 실패의 하위라서 순서가 뜻을 갖습니다.
_CODES: tuple[tuple[type[DomainError], str], ...] = (
    (AnalysisTimeoutError, "TIMEOUT"),
    (AnalysisFailedError, "LLM_PROVIDER_ERROR"),
    (ContextUnavailableError, "CONTEXT_UNAVAILABLE"),
    (ApprovalNotFoundError, "NOT_FOUND"),
)


def code_of(exc: BaseException) -> str:
    for kind, code in _CODES:
        if isinstance(exc, kind):
            return code
    return INTERNAL
