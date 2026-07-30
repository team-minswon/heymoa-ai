"""callback 발송. 재시도하지 않습니다 — 못 받으면 server 워치독이 재요청하고
보관분이 결과를 다시 보냅니다.
"""

import httpx

from heymoa.application.interfaces.notifier import AnalysisNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from heymoa.infrastructure.server.auth import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.schemas import (
    AnalysisErrorBody,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpAnalysisNotifier"]


class HttpAnalysisNotifier(AnalysisNotifier):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def succeeded(
        self, target: CallbackTarget, analysis_id: str, result: AnalysisResult
    ) -> None:
        await self._post(target, SucceededCallback.of(analysis_id, result))

    async def failed(
        self, target: CallbackTarget, analysis_id: str, failure: AnalysisFailedError
    ) -> None:
        # server가 재시도할 가치를 판단하는 코드입니다. 타임아웃만 갈라 보냅니다.
        code = "TIMEOUT" if isinstance(failure, AnalysisTimeoutError) else "LLM_PROVIDER_ERROR"
        await self._post(
            target,
            FailedCallback(
                analysisId=analysis_id,
                error=AnalysisErrorBody(code=code, message=str(failure)),
            ),
        )

    async def _post(self, target: CallbackTarget, body: SucceededCallback | FailedCallback) -> None:
        headers = {INTERNAL_TOKEN_HEADER: target.token} if target.token else {}
        response = await self._client.post(target.url, json=body.model_dump(), headers=headers)
        response.raise_for_status()
