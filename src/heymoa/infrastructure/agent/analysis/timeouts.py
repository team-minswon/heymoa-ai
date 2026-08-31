"""분석 경계가 번역된 실패를 읽는 자리입니다."""

from heymoa.infrastructure.llm.failures import FailureKind, translate

__all__ = ["is_timeout", "worth_retrying"]


def worth_retrying(exc: Exception) -> bool:
    return translate(exc).retryable


def is_timeout(exc: BaseException) -> bool:
    return translate(exc).kind is FailureKind.TIMEOUT
