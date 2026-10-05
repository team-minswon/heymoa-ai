from contextlib import AbstractAsyncContextManager
from typing import Protocol

__all__ = ["TurnHeartbeat"]


class TurnHeartbeat(Protocol):
    async def open_execution(self, turn_id: str) -> str: ...

    def hold_execution(self, turn_id: str, token: str) -> AbstractAsyncContextManager[None]: ...

    async def close_execution(self, turn_id: str, token: str) -> None: ...
