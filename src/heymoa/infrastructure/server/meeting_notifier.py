import logging
from collections.abc import Callable

import httpx

from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.interfaces.meeting_analysis import MeetingResultNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.callback_rejection import (
    close_on_final_rejection,
    is_retryable_conflict,
)
from heymoa.infrastructure.server.schemas.envelope import error_code
from heymoa.infrastructure.server.schemas.meeting_callback import MeetingAnalysisCallback

__all__ = ["HttpMeetingResultNotifier"]

logger = logging.getLogger(__name__)


class HttpMeetingResultNotifier(MeetingResultNotifier):
    def __init__(
        self,
        client: httpx.AsyncClient,
        report_conflict: Callable[[str, str | None], None] = lambda _status, _code: None,
    ) -> None:
        """`report_conflict` 는 server 가 보관 사실과 어긋난다며(409) 받지 않은 콜백의 상태와 오류 코드를 관측에 넘깁니다."""
        self._client = client
        self._report_conflict = report_conflict

    async def notify(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        await self._send(run, target, MeetingAnalysisCallback.as_terminal(run))

    async def notify_progress(self, run: MeetingAnalysisRunDto, target: CallbackTarget) -> None:
        await self._send(run, target, MeetingAnalysisCallback.as_running(run))

    async def _send(
        self, run: MeetingAnalysisRunDto, target: CallbackTarget, body: MeetingAnalysisCallback
    ) -> None:
        request = self._client.build_request("POST", target.url, json=body.model_dump(mode="json"))
        request.headers.pop(INTERNAL_TOKEN_HEADER, None)
        if target.token:
            request.headers[INTERNAL_TOKEN_HEADER] = target.token
        response = await self._client.send(request, follow_redirects=False)
        ids = f"run_id={run.run_id} note_id={run.note_id}"
        if response.status_code == httpx.codes.CONFLICT and not is_retryable_conflict(response):
            # 정해진 영역과 다르거나 이미 거절한 요청입니다. 다시 보내도 같고 그 요청은 server 에서 굳습니다.
            code = error_code(response)
            logger.warning(
                "회의 분석 콜백이 보관 사실과 어긋나 server 가 받지 않았습니다: %s status=%s code=%s",
                ids,
                body.status,
                code,
            )
            self._report_conflict(body.status, code)
            return
        if close_on_final_rejection(logger, response, "회의 분석", ids):
            return
        if response.status_code != httpx.codes.NO_CONTENT:
            raise httpx.HTTPStatusError(
                "회의 분석 callback 수신 확인을 받지 못했습니다.",
                request=response.request,
                response=response,
            )
