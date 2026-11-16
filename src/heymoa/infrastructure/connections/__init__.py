"""외부 의존성 하나에 파일 하나입니다. 연결 · 닫기 · 기동 확인이 그 파일에 있습니다."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from contextlib import AsyncExitStack

import anyio

__all__ = ["Connection", "check_all"]


class Connection(ABC):
    """`open()` 은 연 자리에서 닫기를 `stack` 에 걸어 둡니다. 연 것은 속성으로 꺼냅니다."""

    @abstractmethod
    async def open(self, stack: AsyncExitStack) -> None: ...

    async def check(self) -> None:
        """기동 확인입니다. 어긋나면 여기서 기동이 끝납니다. 볼 것이 없으면 아무것도 안 합니다."""
        return None


async def check_all(connections: Sequence[Connection]) -> None:
    """확인을 동시에 부릅니다. 하나가 실패하면 나머지를 끊고 그 예외로 기동이 끝납니다.

    묶음 예외를 풀어 올립니다. 기동 로그가 무엇이 어긋났는지 한 줄로 말해야 합니다.
    """
    try:
        async with anyio.create_task_group() as group:
            for connection in connections:
                group.start_soon(connection.check)
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from failed
