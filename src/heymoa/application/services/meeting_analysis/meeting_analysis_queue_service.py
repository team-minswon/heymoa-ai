"""server 가 큐에 넣은 회의 분석 요청을 받습니다. 본문은 server 에 되묻고 로그에 싣지 않습니다."""

import logging
from collections.abc import Callable

from heymoa.application.dto.meeting_analysis.run import (
    MeetingNoteDeletedError,
    MeetingRunConflictError,
)
from heymoa.application.dto.queue_events import MeetingAnalysisRequestedDto
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisRequests
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.meeting_execution_service import (
    MeetingExecutionService,
)

__all__ = ["MeetingAnalysisQueueService"]

logger = logging.getLogger(__name__)


class MeetingAnalysisQueueService:
    def __init__(
        self,
        requests: MeetingAnalysisRequests,
        execution: MeetingExecutionService,
        callback_target: Callable[[str], CallbackTarget | None],
    ) -> None:
        """Args:
        callback_target: 보관된 주소로 결과를 보낼 곳을 다시 만듭니다.
        """
        self._requests = requests
        self._execution = execution
        self._callback_target = callback_target

    async def __call__(self, event: MeetingAnalysisRequestedDto) -> bool:
        """큐 메시지 하나를 처리합니다.

        Returns:
            메시지를 지워도 되면 True 입니다.
        """
        request_id, requested_at = event.request_id, event.requested_at
        request = await self._requests.fetch(request_id)
        if request is None:
            return await self._execution.resend_archived(request_id, self._callback_target)
        if request.request_id != request_id:
            raise ValueError("되물은 본문의 요청 ID 가 메시지와 다릅니다")
        try:
            return await self._execution.execute_queued(request, requested_at)
        except MeetingNoteDeletedError:
            logger.info("지운 노트라 회의 분석을 실행하지 않습니다: request_id=%s", request_id)
            return True
        except MeetingRunConflictError as error:
            logger.error(
                "다시 받아도 같은 충돌이라 회의 분석 요청을 지웁니다: request_id=%s reason=%s",
                request_id,
                error,
            )
            return True
