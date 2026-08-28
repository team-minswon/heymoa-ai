import asyncio
from collections.abc import Iterator

import httpx
import openai
from langchain_core.exceptions import OutputParserException

__all__ = ["RETRYABLE", "TIMEOUTS", "is_llm_auth_failure", "is_retryable_llm_failure", "is_timeout"]

TIMEOUTS = (
    TimeoutError,
    asyncio.TimeoutError,
    openai.APITimeoutError,
    httpx.TimeoutException,
)

RETRYABLE = (
    openai.APIConnectionError,
    openai.RateLimitError,
    httpx.TransportError,
    OutputParserException,
)


def _chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        if current.__cause__ is not None:
            current = current.__cause__
        elif current.__suppress_context__:
            current = None
        else:
            current = current.__context__


def is_timeout(exc: BaseException) -> bool:
    return any(isinstance(each, TIMEOUTS) for each in _chain(exc))


def is_llm_auth_failure(exc: BaseException) -> bool:
    """자격 증명이 틀렸습니다. **다시 불러도 같은 답이 옵니다.**

    재시도 대상과 갈라야 하는 이유가 돈입니다. 이것을 일반 실패로 두면 활성 회의마다
    poll 간격으로 유료 호출이 영원히 나갑니다.
    """
    return any(
        isinstance(each, openai.APIStatusError) and each.status_code in {401, 403}
        for each in _chain(exc)
    )


def is_retryable_llm_failure(exc: BaseException) -> bool:
    """연결·파싱 실패와 408/409/429/5xx만 재시도 대상으로 봅니다."""
    return any(_retryable(each) for each in _chain(exc))


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, TIMEOUTS + RETRYABLE):
        return True
    return isinstance(exc, openai.APIStatusError) and (
        exc.status_code in {408, 409, 429} or exc.status_code >= 500
    )
