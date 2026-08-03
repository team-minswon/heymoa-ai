"""타임아웃인지 아닌지 가립니다.

**둘을 안 가리면 server가 재시도할 가치를 판단하지 못합니다.** 타임아웃은 다시 해볼
값이 있고 provider 오류는 대개 없습니다. 계약이 코드를 갈라 놓은 이유입니다.
"""

import asyncio
from collections.abc import Iterator

import httpx
import openai

__all__ = ["RETRYABLE", "TIMEOUTS", "is_timeout", "worth_retrying"]

TIMEOUTS = (
    TimeoutError,
    asyncio.TimeoutError,
    openai.APITimeoutError,
    httpx.TimeoutException,
)
"""셋 다 서로의 하위가 아니라서 하나씩 적어야 합니다.

`asyncio.TimeoutError`는 우리가 건 `asyncio.timeout`이, `APITimeoutError`는 provider
클라이언트가, `httpx.TimeoutException`은 그 아래 전송이 냅니다. 빠뜨리면 타임아웃이
`LLM_PROVIDER_ERROR`로 나갑니다.
"""


RETRYABLE = (
    openai.APIConnectionError,
    openai.RateLimitError,
    httpx.TransportError,
)
"""타임아웃 말고 다시 해볼 값이 있는 실패입니다. 5xx는 아래에서 상태 코드로 봅니다.

**429를 빼지 않습니다.** 재시도가 그것을 먹는다는 전제로 동시 실행에 상한을 안 두고
있습니다 (`docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`).
400과 인증 오류는 일부러 뺐습니다. 두 번 불러도 같고 과금만 늡니다.
"""


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """원인 사슬을 따라갑니다. LangChain이 감싸서 올려보내는 경우가 있습니다.

    `raise ... from None`으로 지운 원인은 안 따라갑니다. 지운 쪽이 "이건 저것과
    무관하다"고 말한 것이라, 그걸 세면 400이 429의 사슬을 타고 재시도됩니다.
    """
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


def worth_retrying(exc: Exception) -> bool:
    """`retry_policy`가 다시 부를지 정합니다. 아는 것만 참입니다."""
    return any(_retryable(each) for each in _chain(exc))


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, TIMEOUTS + RETRYABLE):
        return True
    # 게이트웨이가 낸 5xx입니다. 타입으로 보면 provider마다 다른 클래스라 샙니다.
    return isinstance(exc, openai.APIStatusError) and exc.status_code >= 500
