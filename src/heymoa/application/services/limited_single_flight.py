import logging
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager

import anyio

from heymoa.application.interfaces.locking import SingleFlight

__all__ = ["LimitedSingleFlight"]

logger = logging.getLogger(__name__)


class LimitedSingleFlight(SingleFlight):
    """잠금을 잡기 전에 실행 자리를 확보합니다. 자리가 없으면 재접수에서 다시 시도합니다."""

    def __init__(
        self,
        inner: SingleFlight,
        max_concurrency: int,
        report_claim: Callable[[bool], None] | None = None,
    ) -> None:
        self._inner = inner
        self._capacity = anyio.CapacityLimiter(max_concurrency)
        # 자리가 하나뿐이면 몫을 남길 수 없습니다. 그때는 큐가 밀리면 프로젝트 분석이 밀립니다.
        self._queue_share = anyio.CapacityLimiter(max(1, max_concurrency - 1))
        self._report_claim = report_claim

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        try:
            self._capacity.acquire_nowait()
        except anyio.WouldBlock:
            logger.info("분석 실행 자리 부족: key=%s", key)
            self._report(False)
            yield False
            return
        try:
            self._report(True)
            async with self._inner.claim(key) as acquired:
                yield acquired
        finally:
            self._capacity.release()

    @asynccontextmanager
    async def queue_turn(self) -> AsyncGenerator[None]:
        """큐 소비자가 받기 전에 부릅니다. 큐 몫을 잡고, 자리가 하나라도 빌 때까지 기다립니다.

        **자리는 쥐지 않습니다.** 한가한 long poll 이 자리를 막지 않고, 큐 몫이 전체보다 하나
        적어 큐가 밀려도 프로젝트 분석이 잡을 자리가 남습니다. 받은 뒤에 `take()` 로 잡습니다.
        """
        async with self._queue_share:
            # 빈 자리가 날 때까지 기다렸다가 곧바로 놓습니다. 받기 전까지 자리를 세지 않습니다.
            async with self._capacity:
                pass
            yield

    @contextmanager
    def take(self) -> Iterator[SingleFlight | None]:
        """받은 메시지의 자리를 기다리지 않고 잡습니다. 없으면 `None` 이라 메시지를 되돌립니다.

        받은 `SingleFlight` 는 이 자리 안에서 잠금만 잡습니다 — 자리를 두 번 세지 않습니다.
        """
        try:
            self._capacity.acquire_nowait()
        except anyio.WouldBlock:
            self._report(False)
            yield None
            return
        try:
            self._report(True)
            yield self._inner
        finally:
            self._capacity.release()

    def _report(self, available: bool) -> None:
        if self._report_claim is None:
            return
        try:
            self._report_claim(available)
        except Exception as error:
            logger.debug("분석 실행 한도 관측 실패: error_type=%s", type(error).__name__)
