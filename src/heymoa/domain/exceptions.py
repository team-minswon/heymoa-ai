from enum import StrEnum
from typing import ClassVar

__all__ = [
    "AnalysisFailedError",
    "AnalysisTimeoutError",
    "ContextUnavailableError",
    "DomainError",
    "ErrorCode",
    "code_of",
]


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
    TIMEOUT = "TIMEOUT"
    CONTEXT_UNAVAILABLE = "CONTEXT_UNAVAILABLE"
    INTERNAL = "INTERNAL"


class DomainError(Exception):
    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL


class AnalysisFailedError(DomainError):
    code = ErrorCode.LLM_PROVIDER_ERROR


class AnalysisTimeoutError(AnalysisFailedError):
    code = ErrorCode.TIMEOUT


class ContextUnavailableError(DomainError):
    code = ErrorCode.CONTEXT_UNAVAILABLE


def code_of(exc: BaseException) -> ErrorCode:
    return exc.code if isinstance(exc, DomainError) else ErrorCode.INTERNAL
