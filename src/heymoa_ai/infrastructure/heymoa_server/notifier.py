"""callback 발송.

여기서 실패해도 server 워치독이 10분 뒤 재요청해서 결국 복구된다(APP-73).
짧은 재시도를 두는 건 그 10분을 안 기다리려는 것뿐이다 — 길게 물고 있으면
소비자 하나가 그동안 막힌다.
"""

import asyncio
import logging

import httpx

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.schemas import (
    AnalysisError,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpNotifier"]

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (0.5, 1.0)


class HttpNotifier:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        await self._post(callback_url, SucceededCallback.of(analysis_id, result))

    async def failed(self, callback_url: str, analysis_id: str, code: str, message: str) -> None:
        payload = FailedCallback(
            analysisId=analysis_id, error=AnalysisError(code=code, message=message)
        )
        await self._post(callback_url, payload)

    async def _post(self, url: str, payload: SucceededCallback | FailedCallback) -> None:
        body = payload.model_dump()
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = await self._client.post(url, json=body)
                response.raise_for_status()
                return
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                # 4xx는 payload가 틀린 것이다. 같은 걸 또 보내봐야 같은 답이 온다.
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    raise
                if attempt == MAX_ATTEMPTS - 1:
                    raise
                logger.warning(
                    "callback 재시도 %d/%d: analysis_id=%s, %s",
                    attempt + 1,
                    MAX_ATTEMPTS,
                    payload.analysisId,
                    exc,
                )
                await asyncio.sleep(BACKOFF_SECONDS[attempt])
