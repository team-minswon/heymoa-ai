import asyncio
import logging

from heymoa.application.dto.note_reconnection import (
    GroupResult,
    NoteReconnection,
    ReconnectionResult,
)
from heymoa.application.dto.queue_events import NoteReconnectionRequestedDto
from heymoa.application.interfaces.deletion.note_reconnection import (
    NoteReconnectionRequests,
    NoteReconnector,
    ReconnectorUnavailableError,
)
from heymoa.application.services.note_reconnection_validation import (
    has_candidates,
    validate_input,
    validate_result,
)

__all__ = ["NoteReconnectionService"]

logger = logging.getLogger(__name__)


class NoteReconnectionService:
    def __init__(
        self,
        requests: NoteReconnectionRequests,
        reconnector: NoteReconnector,
        timeout_seconds: float,
    ) -> None:
        self._requests = requests
        self._reconnector = reconnector
        self._timeout_seconds = timeout_seconds

    async def __call__(self, event: NoteReconnectionRequestedDto) -> bool:
        request_id, project_id = event.request_id, event.project_id
        inputs = await self._requests.fetch(request_id)
        if inputs is None:
            return True
        if (inputs.request_id, inputs.project_id) != (request_id, project_id):
            raise ValueError("재연결 본문의 요청 또는 프로젝트가 메시지와 다릅니다")
        validate_input(inputs)
        result = await self._judge(inputs)
        await self._requests.submit(result)
        logger.info(
            "회의 삭제 재연결을 종결했습니다: request_id=%s status=%s groups=%d",
            request_id,
            result.status,
            len(result.groups),
        )
        return True

    async def _judge(self, inputs: NoteReconnection) -> ReconnectionResult:
        if not has_candidates(inputs):
            return ReconnectionResult(
                inputs.request_id,
                inputs.input_version,
                "SUCCEEDED",
                tuple(GroupResult(group.group_id, (), (), ()) for group in inputs.groups),
                None,
            )
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await self._reconnector.reconnect(inputs)
            validate_result(inputs, result)
            return result
        except ReconnectorUnavailableError:
            raise
        except Exception as error:
            logger.warning(
                "회의 삭제 재연결 판정에 실패했습니다: request_id=%s error_type=%s",
                inputs.request_id,
                type(error).__name__,
            )
            return ReconnectionResult(
                inputs.request_id, inputs.input_version, "FAILED", (), "RECONNECTION_FAILED"
            )
