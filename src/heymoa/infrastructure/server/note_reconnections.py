import httpx

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult
from heymoa.infrastructure.server.meeting_requests import REQUEST_GONE
from heymoa.infrastructure.server.schemas.envelope import error_code
from heymoa.infrastructure.server.schemas.note_reconnections import (
    ReconnectionInputBody,
    ReconnectionResultBody,
)

__all__ = ["HttpNoteReconnectionRequests"]


class HttpNoteReconnectionRequests:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def fetch(self, request_id: str) -> NoteReconnection | None:
        response = await self._client.get(f"/internal/v1/note-deletion-reconnections/{request_id}")
        if response.status_code == 404 and error_code(response) == REQUEST_GONE:
            return None
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("재연결 본문 조회의 성공 상태가 계약과 다릅니다")
        return ReconnectionInputBody.model_validate(response.json()).to_input()

    async def submit(self, result: ReconnectionResult) -> None:
        response = await self._client.post(
            f"/internal/v1/callbacks/note-deletion-reconnections/{result.request_id}",
            json=ReconnectionResultBody.from_result(result).model_dump(mode="json"),
        )
        if response.status_code == 204:
            return
        if (response.status_code, error_code(response)) in {
            (404, REQUEST_GONE),
            (409, "MEETING_ANALYSIS_CONFLICT"),
        }:
            return
        response.raise_for_status()
        raise ValueError("재연결 결과 반영의 성공 상태가 계약과 다릅니다")
