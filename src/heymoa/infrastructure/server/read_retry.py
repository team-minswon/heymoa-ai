"""AI → App Server 읽기의 제한 재시도입니다."""

import asyncio
import logging
from typing import Any

import httpx

from heymoa.application.policies.runtime import ServerReadRetryPolicy

__all__ = ["get_with_retry"]

logger = logging.getLogger(__name__)

_TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


async def get_with_retry(
    client: httpx.AsyncClient,
    path: str,
    policy: ServerReadRetryPolicy | None,
    **kwargs: Any,
) -> httpx.Response:
    """연결·시간 초과·5xx만 다시 읽습니다. 정책이 없으면 단발 호출입니다."""
    max_attempts = policy.max_attempts if policy is not None else 1
    for attempt in range(1, max_attempts + 1):
        try:
            response = await client.get(path, **kwargs)
        except asyncio.CancelledError:
            raise
        except _TRANSIENT_ERRORS as error:
            if attempt >= max_attempts:
                raise
            await _backoff(policy, path, attempt, type(error).__name__)
            continue
        if response.status_code < 500 or attempt >= max_attempts:
            return response
        await response.aclose()
        await _backoff(policy, path, attempt, f"http_{response.status_code}")
    raise AssertionError("App Server 읽기 retry 반복문이 결과 없이 끝났습니다")


async def _backoff(
    policy: ServerReadRetryPolicy | None, path: str, attempt: int, failure: str
) -> None:
    if policy is None:
        return
    delay = min(policy.initial_backoff_seconds * 2 ** (attempt - 1), policy.max_backoff_seconds)
    logger.warning(
        "App Server 읽기 재시도: path=%s failure=%s attempt=%s max_attempts=%s",
        path,
        failure,
        attempt,
        policy.max_attempts,
    )
    await asyncio.sleep(delay)
