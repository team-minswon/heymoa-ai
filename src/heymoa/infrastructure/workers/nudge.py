import asyncio

__all__ = ["Nudge"]


class Nudge:
    """주기 작업을 다음 주기보다 먼저 깨웁니다.

    잠든 사이에 여러 번 깨워도 한 번 깹니다.
    """

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def wake(self) -> None:
        self._event.set()

    async def sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._event.wait(), seconds)
        except TimeoutError:
            pass
        self._event.clear()
