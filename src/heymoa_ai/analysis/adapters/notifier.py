"""callback 발송.

재시도하지 않습니다. server 워치독이 타임아웃을 보고 재요청하면 멱등성 캐시가
결과를 다시 보냅니다. 여기 재시도를 두면 같은 일을 두 곳에서 하게 됩니다.

callback도 `/internal` 경로라 `X-Internal-Token`을 실어야 합니다 — 조회 client와
같은 시크릿입니다. 빠뜨리면 401이라 결과가 저장되지 않습니다 (APP-122).

**단, `callbackUrl`은 요청이 주는 값이라 신뢰 origin일 때만 싣습니다.** 확인 없이
실으면 `callbackUrl=https://attacker.example`로 부른 요청자가 내부 시크릿을 가져갑니다.
계약상 callbackUrl은 heymoa-server뿐이라, 그 origin이 아니면 토큰을 뗍니다.
"""

import httpx

from heymoa_ai.analysis.adapters.callbacks import (
    AnalysisError,
    FailedCallback,
    SucceededCallback,
)
from heymoa_ai.analysis.domain.entities import AnalysisResult
from heymoa_ai.analysis.domain.errors import AnalysisFailedError, AnalysisTimeoutError
from heymoa_ai.analysis.domain.origin import same_origin
from heymoa_ai.platform.contract import LLM_PROVIDER_ERROR, TIMEOUT
from heymoa_ai.platform.web.internal_auth import HEADER

__all__ = ["HttpNotifier"]


class HttpNotifier:
    def __init__(self, client: httpx.AsyncClient, token: str, trusted_origin: str) -> None:
        self._client = client
        self._token = token
        self._trusted_origin = trusted_origin

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        await self._post(callback_url, SucceededCallback.of(analysis_id, result))

    async def failed(
        self, callback_url: str, analysis_id: str, failure: AnalysisFailedError
    ) -> None:
        """도메인 실패를 계약 코드로 옮깁니다.

        **server가 재시도할 가치를 판단하는 근거입니다.** provider별 타임아웃 타입을 아는
        것은 analyzer이고, 여기까지 올라올 땐 이미 `AnalysisTimeoutError`로 감싸여 있습니다.
        `INVALID_TRANSCRIPT`는 안 옵니다 — 요청 검증에서 막힙니다.
        """
        code = TIMEOUT if isinstance(failure, AnalysisTimeoutError) else LLM_PROVIDER_ERROR
        payload = FailedCallback(
            analysisId=analysis_id, error=AnalysisError(code=code, message=str(failure))
        )
        await self._post(callback_url, payload)

    async def _post(self, url: str, payload: SucceededCallback | FailedCallback) -> None:
        headers = {HEADER: self._token} if same_origin(url, self._trusted_origin) else {}
        response = await self._client.post(url, json=payload.model_dump(), headers=headers)
        response.raise_for_status()
