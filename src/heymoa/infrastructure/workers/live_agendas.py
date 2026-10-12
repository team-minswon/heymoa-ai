import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa.application.services.agendas.live_settle_service import LiveAgendaSettleService

__all__ = ["LiveAgendaWorker"]

logger = logging.getLogger(__name__)


class LiveAgendaWorker:
    """회의 중 안건 확정을 할 때가 된 회의를 주기로 집습니다. 분류 cycle 밖에서 돌아 분류를 막지 않습니다."""

    def __init__(
        self,
        service: LiveAgendaSettleService,
        *,
        interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._service = service
        self._interval = interval_seconds
        self._sleep = sleep

    async def run(self) -> None:
        while True:
            try:
                report = await self._service.tick()
            except Exception:  # noqa: BLE001 — 한 주기의 실패가 작업을 멈추지 않습니다
                logger.exception("회의 중 안건 확정 주기 실패")
            else:
                if report.due:
                    logger.info(
                        "회의 중 안건 확정: due=%s settled=%s failed=%s",
                        report.due,
                        report.settled,
                        report.failed,
                    )
            await self._sleep(self._interval)
