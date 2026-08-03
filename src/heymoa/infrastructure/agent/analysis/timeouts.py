"""타임아웃인지 아닌지 가립니다.

**둘을 안 가리면 server가 재시도할 가치를 판단하지 못합니다.** 타임아웃은 다시 해볼
값이 있고 provider 오류는 대개 없습니다. 계약이 코드를 갈라 놓은 이유입니다.
"""

import asyncio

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
    openai.InternalServerError,
    httpx.TransportError,
)
"""타임아웃 말고 다시 해볼 값이 있는 실패입니다.

429가 여기 있어야 합니다. 분석 섹션 셋이 같이 돌 때 게이트웨이가 그것을 내고,
재시도가 그걸 먹는다는 전제로 동시 실행에 상한을 안 두고 있습니다
(`docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`).

400과 인증 오류는 일부러 뺐습니다. 두 번 불러도 같고 과금만 늡니다.
"""


def _in_chain(exc: BaseException, kinds: tuple[type[BaseException], ...]) -> bool:
    """원인 사슬을 따라갑니다. LangChain이 감싸서 올려보내는 경우가 있습니다."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, kinds):
            return True
        current = current.__cause__ or current.__context__
    return False


def is_timeout(exc: BaseException) -> bool:
    return _in_chain(exc, TIMEOUTS)


def worth_retrying(exc: Exception) -> bool:
    """`retry_policy`가 다시 부를지 정합니다. 아는 것만 참입니다."""
    return _in_chain(exc, TIMEOUTS + RETRYABLE)
