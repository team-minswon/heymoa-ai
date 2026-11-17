"""큐 받기가 이어서 실패하는지 세고 알립니다."""

import logging
from collections.abc import Callable

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver

__all__ = ["ReceiveHealth"]

logger = logging.getLogger(__name__)

ALERT_AFTER_SECONDS = 300
"""받기가 이만큼 이어서 실패하면 ERROR 로 알립니다. 그동안 큐의 요청은 아무도 꺼내지 않습니다."""


class ReceiveHealth:
    """받기 실패를 접어 알리고, 회복하면 한 번 알립니다."""

    def __init__(
        self,
        queue_name: str,
        *,
        observer: QueueConsumerObserver,
        monotonic: Callable[[], float],
    ) -> None:
        self._queue_name = queue_name
        self._observer = observer
        self._monotonic = monotonic
        self._failing: str | None = None
        self._failing_since: float | None = None
        self._alerted = False

    def report_failure(self, error: Exception) -> None:
        """같은 실패는 처음 한 번만 올리고, 5분을 넘기면 ERROR 를 한 번 냅니다."""
        error_type = type(error).__name__
        self._observer.report_receive_failure(self._queue_name, error_type)
        now = self._monotonic()
        if self._failing_since is None:
            self._failing_since = now
        level = logging.DEBUG if self._failing == error_type else logging.WARNING
        self._failing = error_type
        logger.log(
            level,
            "큐 수신에 실패했습니다: queue=%s error_type=%s %s",
            self._queue_name,
            error_type,
            failure_where(error),
        )
        failing = now - self._failing_since
        if failing >= ALERT_AFTER_SECONDS and not self._alerted:
            self._alerted = True
            logger.error(
                "큐 수신이 5분 넘게 이어서 실패합니다: queue=%s error_type=%s failing_seconds=%d",
                self._queue_name,
                error_type,
                failing,
            )

    def report_recovery(self) -> None:
        """실패하던 받기가 다시 됐으면 알리고 셈을 비웁니다."""
        if self._failing_since is None:
            return
        logger.info(
            "큐 수신이 회복했습니다: queue=%s error_type=%s failing_seconds=%d",
            self._queue_name,
            self._failing,
            self._monotonic() - self._failing_since,
        )
        self._failing = None
        self._failing_since = None
        self._alerted = False
