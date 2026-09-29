"""server 가 큐에 넣은 회의 분석 요청을 받습니다 (APP-751).

메시지에는 요청 ID 와 요청 시각만 있습니다. 본문(전사)은 server 에 되묻고 로그에 싣지 않습니다.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from heymoa.application.dto.meeting_analysis.run import (
    MeetingInputConflictError,
    MeetingNoteDeletedError,
    MeetingResultRejectedError,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.meeting_analysis import MeetingAnalysisRequests
from heymoa.application.services.meeting_execution import MeetingExecution

__all__ = ["QueuedMeetingAnalysis"]

logger = logging.getLogger(__name__)


class QueuedMeetingAnalysis:
    def __init__(self, requests: MeetingAnalysisRequests, execution: MeetingExecution) -> None:
        self._requests = requests
        self._execution = execution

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
            logger.info("server 에 없는 회의 분석 요청이라 지웁니다: request_id=%s", request_id)
            return True
        if request.request_id != request_id:
            raise ValueError("되물은 본문의 요청 ID 가 메시지와 다릅니다")
        try:
            return await self._execution.execute_queued(request, requested_at)
        except MeetingNoteDeletedError:
            logger.info("지운 노트라 회의 분석을 실행하지 않습니다: request_id=%s", request_id)
            return True
        except (MeetingInputConflictError, MeetingResultRejectedError) as error:
            # 다시 받아도 결과가 안 바뀌는 거절입니다. 남기면 재배달만 하다 DLQ 로 갑니다.
            logger.error(
                "다시 받아도 같은 거절이라 회의 분석 요청을 지웁니다: request_id=%s error_type=%s",
                request_id,
                type(error).__name__,
            )
            return True
