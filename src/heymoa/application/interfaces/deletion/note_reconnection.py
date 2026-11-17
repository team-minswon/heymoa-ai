from typing import Protocol

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult

__all__ = ["NoteReconnectionRequests", "NoteReconnector", "ReconnectorUnavailableError"]


class NoteReconnectionRequests(Protocol):
    async def fetch(self, request_id: str) -> NoteReconnection | None: ...

    async def submit(self, result: ReconnectionResult) -> None:
        """재연결 결과를 보냅니다. 수락·동일 중복·이미 무효인 요청은 종결하고, 전송·계약 오류는 올립니다."""
        ...


class NoteReconnector(Protocol):
    async def reconnect(self, inputs: NoteReconnection) -> ReconnectionResult: ...


class ReconnectorUnavailableError(Exception):
    """다시 하면 달라질 실패입니다(제공자 바쁨·연결·시간 초과). 메시지를 남겨 재배달로 다시 돕니다."""
