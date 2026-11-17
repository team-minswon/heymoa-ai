"""App Server 읽기를 정해진 횟수만큼 다시 시도합니다."""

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
    """GET 을 보내고 연결 오류·시간 초과·5xx 일 때만 다시 읽습니다.

    Args:
        client: 내부 API 클라이언트입니다.
        path: 읽을 경로입니다.
        policy: 재시도 정책입니다. None 이면 한 번만 부릅니다.
        **kwargs: `client.get` 에 그대로 넘길 인자입니다.

    Returns:
        마지막 시도의 응답입니다.
    """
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
    delay = policy.delay(attempt)
    logger.warning(
        "App Server 읽기 재시도: path=%s failure=%s attempt=%s max_attempts=%s",
        path,
        failure,
        attempt,
        policy.max_attempts,
    )
    await asyncio.sleep(delay)
