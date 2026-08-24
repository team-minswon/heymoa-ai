"""기존 분석 경계가 공통 LLM 실패 정책을 사용하는 호환 계층입니다."""

from heymoa.infrastructure.llm.failures import (
    RETRYABLE,
    TIMEOUTS,
    is_retryable_llm_failure,
    is_timeout,
)

__all__ = ["RETRYABLE", "TIMEOUTS", "is_timeout", "worth_retrying"]


def worth_retrying(exc: Exception) -> bool:
    return is_retryable_llm_failure(exc)
