"""callback 발송. 재시도하지 않습니다 — 못 받으면 server 워치독이 재요청하고
보관분이 결과를 다시 보냅니다.
"""

import httpx

from heymoa.application.interfaces.notifier import AnalysisNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.failures import code_of
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import AnalysisFailedError
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.schemas import (
    AnalysisErrorBody,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpAnalysisNotifier"]


class HttpAnalysisNotifier(AnalysisNotifier):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def notify_succeeded(
        self, target: CallbackTarget, analysis_id: str, result: AnalysisResult
    ) -> None:
        await self._post(target, SucceededCallback.of(analysis_id, result))

    async def notify_failed(
        self, target: CallbackTarget, analysis_id: str, failure: AnalysisFailedError
    ) -> None:
        # server가 재시도할 가치를 이 코드로 판단합니다.
        await self._post(
            target,
            FailedCallback(
                analysis_id=analysis_id,
                error=AnalysisErrorBody(code=code_of(failure), message=str(failure)),
            ),
        )

    async def _post(self, target: CallbackTarget, body: SucceededCallback | FailedCallback) -> None:
        headers = {INTERNAL_TOKEN_HEADER: target.token} if target.token else {}
        # **`None`인 필드는 안 보냅니다.** 새 필드를 옛 server가 모를 때 조용히 빠지게 해서
        # 배포 순서에 여유를 둡니다. 값이 있으면 그대로 나갑니다.
        body_json = body.model_dump(exclude_none=True)
        response = await self._client.post(target.url, json=body_json, headers=headers)
        response.raise_for_status()
