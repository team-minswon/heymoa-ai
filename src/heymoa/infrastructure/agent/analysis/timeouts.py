"""타임아웃인지 아닌지 가립니다.

**둘을 안 가리면 server가 재시도할 가치를 판단하지 못합니다.** 타임아웃은 다시 해볼
값이 있고 provider 오류는 대개 없습니다. 계약이 코드를 갈라 놓은 이유입니다.
"""

import asyncio

import httpx
import openai
from langgraph._internal._retry import default_retry_on

__all__ = ["TIMEOUTS", "is_timeout", "worth_retrying"]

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


def is_timeout(exc: BaseException) -> bool:
    """원인 사슬을 따라갑니다. LangChain이 감싸서 올려보내는 경우가 있습니다."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TIMEOUTS):
            return True
        current = current.__cause__ or current.__context__
    return False


def worth_retrying(exc: Exception) -> bool:
    """`retry_policy`가 다시 부를지 정합니다.

    **기본 정책을 그대로 쓰면 재시도가 한 번도 안 일어납니다.** LangGraph의
    `default_retry_on`은 `OSError` 하위를 "코드 버그"로 보고 거르는데, `TimeoutError`가
    바로 `OSError` 하위입니다. 우리가 노드에 건 `asyncio.timeout`이 내는 것이 그것이라,
    가장 다시 해볼 값이 있는 실패가 걸러집니다.

    우리 버그(`ValueError`·`TypeError` 등)는 여전히 안 부릅니다. 두 번 불러도 같습니다.
    그 판정은 LangGraph의 것을 그대로 씁니다 — 목록을 우리가 또 관리하면 갈라집니다.
    """
    if is_timeout(exc):
        return True
    return bool(default_retry_on(exc))
