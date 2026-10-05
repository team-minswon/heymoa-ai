"""server 가 큐에 넣은 회의 분석 요청을 받습니다 (APP-751).

메시지에는 요청 ID 와 요청 시각만 있습니다. 본문(전사)은 server 에 되묻고 로그에 싣지 않습니다.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from heymoa.application.dto.meeting_analysis.run import (
    MeetingNoteDeletedError,
    MeetingRunConflictError,
)
from heymoa.application.identifiers.tsid import parse_tsid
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
        """`callback_target` 은 보관된 주소로 보낼 곳을 다시 만듭니다. 토큰은 보관하지 않기 때문입니다."""
        self._requests = requests
        self._execution = execution
        self._callback_target = callback_target

    async def __call__(self, payload: Mapping[str, Any]) -> bool:
        """지워도 되면 참입니다. 모양이 틀리면 `ValueError` 라 메시지가 남아 DLQ 로 갑니다."""
        try:
            request_id = parse_tsid(payload["requestId"])
            requested_at = datetime.fromisoformat(payload["requestedAt"])
        except (KeyError, TypeError) as error:
            raise ValueError("회의 분석 요청 메시지의 모양이 다릅니다") from error
        if requested_at.tzinfo is None:
            raise ValueError("요청 시각에 시간대가 없습니다")
        request = await self._requests.fetch(request_id)
        if request is None:
            # 요청 기한을 넘긴 재배달입니다. 보관된 종결 결과가 있으면 server 로 다시 보내고 지웁니다.
            return await self._execution.resend_archived(request_id, self._callback_target)
        if request.request_id != request_id:
            raise ValueError("되물은 본문의 요청 ID 가 메시지와 다릅니다")
        try:
            return await self._execution.execute_queued(request, requested_at)
        except MeetingNoteDeletedError:
            logger.info("지운 노트라 회의 분석을 실행하지 않습니다: request_id=%s", request_id)
            return True
        except MeetingRunConflictError as error:
            # 같은 요청의 다른 입력처럼 다시 받아도 같은 충돌입니다. 남기면 재배달만 하다 DLQ 로 갑니다.
            logger.error(
                "다시 받아도 같은 충돌이라 회의 분석 요청을 지웁니다: request_id=%s reason=%s",
                request_id,
                error,
            )
            return True
