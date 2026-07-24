"""callback 발송.

재시도하지 않습니다. server 워치독이 타임아웃을 보고 재요청하면 멱등성 캐시가
결과를 다시 보냅니다. 여기 재시도를 두면 같은 일을 두 곳에서 하게 됩니다.

callback도 `/internal` 경로라 `X-Internal-Token`을 실어야 합니다 — 조회 client와
같은 시크릿입니다. 빠뜨리면 401이라 결과가 저장되지 않습니다 (APP-122).

**단, `callbackUrl`은 요청이 주는 값이라 신뢰 origin일 때만 싣습니다.** 확인 없이
실으면 `callbackUrl=https://attacker.example`로 부른 요청자가 내부 시크릿을 가져갑니다.
계약상 callbackUrl은 heymoa-server뿐이라, 그 origin이 아니면 토큰을 뗍니다.
"""

from urllib.parse import urlsplit

import httpx

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.context_client import HEADER
from heymoa_ai.infrastructure.heymoa_server.schemas import (
    AnalysisError,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpNotifier"]


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str | None, int | None]:
    """scheme·host·port로 정규화합니다. 경로는 안 봅니다 — callback 경로는 analysisId로 바뀝니다.

    `netloc` 문자열을 그대로 비교하면 HTTP 기준 같은 origin(`host`와 `host:443`, 호스트
    대소문자)도 다르다고 봐서, 정상 callback인데 토큰이 빠져 401이 납니다. `hostname`은
    urlsplit이 소문자로 주고, 포트는 생략 시 scheme 기본값으로 채웁니다.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    return (scheme, parts.hostname, parts.port or _DEFAULT_PORTS.get(scheme))


class HttpNotifier:
    def __init__(self, client: httpx.AsyncClient, token: str, trusted_origin: str) -> None:
        self._client = client
        self._token = token
        self._trusted = _origin(trusted_origin)

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        await self._post(callback_url, SucceededCallback.of(analysis_id, result))

    async def failed(self, callback_url: str, analysis_id: str, code: str, message: str) -> None:
        payload = FailedCallback(
            analysisId=analysis_id, error=AnalysisError(code=code, message=message)
        )
        await self._post(callback_url, payload)

    async def _post(self, url: str, payload: SucceededCallback | FailedCallback) -> None:
        headers = {HEADER: self._token} if _origin(url) == self._trusted else {}
        response = await self._client.post(url, json=payload.model_dump(), headers=headers)
        response.raise_for_status()
