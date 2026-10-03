import logging

import httpx

from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.interfaces.meeting_analysis import MeetingResultNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.callback_rejection import close_on_final_rejection
from heymoa.infrastructure.server.schemas.meeting_callback import MeetingAnalysisCallback

__all__ = ["HttpMeetingResultNotifier"]

logger = logging.getLogger(__name__)


class HttpMeetingResultNotifier(MeetingResultNotifier):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        body = MeetingAnalysisCallback.of(run)
        request = self._client.build_request("POST", target.url, json=body.model_dump(mode="json"))
        request.headers.pop(INTERNAL_TOKEN_HEADER, None)
        if target.token:
            request.headers[INTERNAL_TOKEN_HEADER] = target.token
        response = await self._client.send(request, follow_redirects=False)
        if close_on_final_rejection(
            logger, response, "회의 분석", f"run_id={run.run_id} note_id={run.note_id}"
        ):
            return
        if response.status_code != httpx.codes.NO_CONTENT:
            raise httpx.HTTPStatusError(
                "회의 분석 callback 수신 확인을 받지 못했습니다.",
                request=response.request,
                response=response,
            )
