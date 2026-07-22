"""callback 발송.

재시도하지 않습니다. server 워치독이 타임아웃을 보고 재요청하면 멱등성 캐시가
결과를 다시 보냅니다. 여기 재시도를 두면 같은 일을 두 곳에서 하게 됩니다.
"""

import httpx

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.schemas import (
    AnalysisError,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpNotifier"]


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
        response = await self._client.post(url, json=payload.model_dump())
        response.raise_for_status()
