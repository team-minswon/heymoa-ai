import asyncio
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from heymoa.application.dto.note_reconnection import (
    GroupResult,
    NoteReconnection,
    ReconnectionResult,
)
from heymoa.application.identifiers.tsid import validate_tsid_wire
from heymoa.application.interfaces.note_reconnection import (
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

    async def __call__(self, payload: Mapping[str, Any]) -> bool:
        request_id, project_id = _event(payload)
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
        except (ReconnectorUnavailableError, TimeoutError):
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


def _event(payload: Mapping[str, Any]) -> tuple[str, str]:
    try:
        request_id = validate_tsid_wire(payload["requestId"])
        project_id = validate_tsid_wire(payload["projectId"])
        requested_at = datetime.fromisoformat(payload["requestedAt"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("재연결 요청 메시지의 모양이 다릅니다") from error
    if requested_at.utcoffset() is None:
        raise ValueError("재연결 요청 시각에 시간대가 없습니다")
    return request_id, project_id
