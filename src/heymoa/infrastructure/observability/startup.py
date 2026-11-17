"""기동에 걸린 시간과 켠 lane 을 남깁니다."""

import logging
from collections.abc import Sequence

from opentelemetry import metrics
from opentelemetry.metrics import Meter

__all__ = ["StartupObserver"]

logger = logging.getLogger(__name__)


class StartupObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        self._stage_ms = (meter or metrics.get_meter(__name__)).create_histogram(
            "heymoa.startup.stage.duration", unit="ms"
        )

    def report_start(self, lanes: Sequence[str]) -> None:
        logger.info("기동을 시작합니다: lanes=%s", ",".join(lanes))

    def report_stage(self, stage: str, elapsed_ms: float) -> None:
        logger.info("기동 단계를 열었습니다: stage=%s elapsed_ms=%.0f", stage, elapsed_ms)
        self._stage_ms.record(elapsed_ms, {"stage": stage})

    def report_ready(self, elapsed_ms: float) -> None:
        logger.info("기동을 마쳤습니다: elapsed_ms=%.0f", elapsed_ms)
