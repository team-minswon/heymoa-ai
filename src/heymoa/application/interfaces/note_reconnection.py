from typing import Protocol

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult

__all__ = ["NoteReconnectionRequests", "NoteReconnector"]


class NoteReconnectionRequests(Protocol):
    async def fetch(self, request_id: str) -> NoteReconnection | None: ...

    async def submit(self, result: ReconnectionResult) -> None:
        """수락·동일 중복 또는 이미 무효가 된 요청은 종결하고, 전송·계약 오류는 올립니다."""
        ...


class NoteReconnector(Protocol):
    async def reconnect(self, inputs: NoteReconnection) -> ReconnectionResult: ...
