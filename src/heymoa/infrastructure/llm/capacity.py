"""요약 단위가 확보한 자리는 같은 task의 프롬프트 조회·재시도까지 유지합니다.

자식 task는 별도 자리를 얻어야 하므로, 자리를 가진 단위는 모델 호출을 직접 기다립니다.
"""

from types import TracebackType

import anyio

__all__ = ["ModelCallCapacity"]


class ModelCallCapacity:
    def __init__(self, total: int) -> None:
        self._limit = anyio.CapacityLimiter(total)
        self._depths: dict[int, int] = {}

    async def __aenter__(self) -> None:
        borrower = anyio.get_current_task().id
        if borrower not in self._depths:
            await self._limit.acquire_on_behalf_of(borrower)
            self._depths[borrower] = 0
        self._depths[borrower] += 1

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        borrower = anyio.get_current_task().id
        self._depths[borrower] -= 1
        if not self._depths[borrower]:
            del self._depths[borrower]
            self._limit.release_on_behalf_of(borrower)
