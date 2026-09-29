import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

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
    async def reserve(self) -> AsyncGenerator[SingleFlight]:
        """자리가 날 때까지 기다려 잡습니다. 큐 소비자가 메시지를 받기 전에 부릅니다.

        받은 `SingleFlight` 는 이 자리 안에서 잠금만 잡습니다 — 자리를 두 번 세지 않습니다.
        """
        async with self._capacity:
            yield self._inner

    def _report(self, available: bool) -> None:
        if self._report_claim is None:
            return
        try:
            self._report_claim(available)
        except Exception as error:
            logger.debug("분석 실행 한도 관측 실패: error_type=%s", type(error).__name__)
