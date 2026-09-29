from opentelemetry import metrics
from opentelemetry.metrics import Meter
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

__all__ = ["DatabasePoolObserver"]


class DatabasePoolObserver:
    """일반 DB 풀에서 지금 빌려 간 연결 수를 셉니다. 연결 예산을 얼마나 쓰는지 보는 자리입니다."""

    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._checked_out = meter.create_up_down_counter("heymoa.db.pool.checked_out")

    def watch(self, engine: AsyncEngine) -> None:
        event.listen(engine.sync_engine, "checkout", self.report_checkout)
        event.listen(engine.sync_engine, "checkin", self.report_checkin)

    def report_checkout(self, *_: object) -> None:
        self._checked_out.add(1)

    def report_checkin(self, *_: object) -> None:
        self._checked_out.add(-1)
