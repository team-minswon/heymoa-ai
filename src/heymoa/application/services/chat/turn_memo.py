"""턴 하나 동안 같은 키의 조회를 한 번만 돌리는 기억 창구를 담습니다."""

import asyncio
from collections.abc import Awaitable, Callable, Hashable

__all__ = ["TurnMemo"]


class TurnMemo[K: Hashable, V]:
    """같은 키의 조회는 한 번만 돌리고, 그 결과를 턴이 끝날 때까지 들고 있습니다."""

    def __init__(self) -> None:
        self._loads: dict[K, asyncio.Future[V]] = {}

    async def get(self, key: K, load: Callable[[], Awaitable[V]]) -> V:
        """키의 결과를 돌려주고, 처음 묻는 키면 `load` 로 읽습니다.

        실패한 결과도 같은 턴에는 그대로 돌려주고 다시 읽지 않습니다. 기다리던 호출자 하나가
        취소되어도 같은 키를 기다리는 다른 호출자의 조회는 이어집니다.
        """
        if key not in self._loads:
            self._loads[key] = asyncio.ensure_future(load())
        return await asyncio.shield(self._loads[key])

    def cancel(self) -> list[asyncio.Future[V]]:
        """진행 중인 조회를 취소하고 거둘 대상을 돌려줍니다. 기억은 비우지 않습니다."""
        pending = list(self._loads.values())
        for load in pending:
            load.cancel()
        return pending

    def clear(self) -> None:
        """기억을 비웁니다."""
        self._loads.clear()
