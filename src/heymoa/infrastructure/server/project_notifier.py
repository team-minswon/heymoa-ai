import logging

import httpx

from heymoa.application.dto.project_analysis.run import ProjectAnalysisRunDto
from heymoa.application.interfaces.project_analysis import ProjectResultNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.callback_rejection import close_on_final_rejection
from heymoa.infrastructure.server.schemas.project_callback import ProjectAnalysisCallback

__all__ = ["HttpProjectResultNotifier"]

logger = logging.getLogger(__name__)


class HttpProjectResultNotifier(ProjectResultNotifier):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
        body = ProjectAnalysisCallback.of(run)
        request = self._client.build_request(
            "POST", target.url, json=body.model_dump(mode="json", exclude_unset=True)
        )
        request.headers.pop(INTERNAL_TOKEN_HEADER, None)
        if target.token:
            request.headers[INTERNAL_TOKEN_HEADER] = target.token
        response = await self._client.send(request, follow_redirects=False)
        if close_on_final_rejection(logger, response, "프로젝트 분석", f"run_id={run.run_id}"):
            return
        if response.status_code != httpx.codes.NO_CONTENT:
            raise httpx.HTTPStatusError(
                "프로젝트 분석 callback 수신 확인을 받지 못했습니다.",
                request=response.request,
                response=response,
            )
