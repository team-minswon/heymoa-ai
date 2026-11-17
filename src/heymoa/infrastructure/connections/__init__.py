"""외부 의존성마다 연결 · 닫기 · 기동 확인을 담는 연결 타입입니다."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from contextlib import AsyncExitStack

import anyio

__all__ = ["Connection", "check_all"]


class Connection(ABC):
    """외부 의존성 하나의 연결입니다. `open()` 은 닫기를 `stack` 에 걸어 두고, 연 것은 속성으로 내놓습니다."""

    @abstractmethod
    async def open(self, stack: AsyncExitStack) -> None: ...

    async def check(self) -> None:
        """기동 때 연결이 쓸 만한지 확인합니다. 확인할 것이 없으면 아무것도 하지 않습니다."""
        return None


async def check_all(connections: Sequence[Connection]) -> None:
    """연결들의 기동 확인을 동시에 부릅니다.

    Raises:
        Exception: 처음 실패한 확인의 예외를 묶음에서 풀어 그대로 올립니다.
    """
    try:
        async with anyio.create_task_group() as group:
            for connection in connections:
                group.start_soon(connection.check)
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from failed
