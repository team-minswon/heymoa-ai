"""채팅 턴의 중지 지연과 실행 중 턴 수를 지표로 바꿉니다(APP-880)."""

import logging
from collections.abc import Callable, Iterable
from functools import wraps

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Meter, Observation

from heymoa.application.interfaces.turn_observer import TURN_END_REASONS, TurnEnd, TurnObserver

__all__ = ["ChatTurnObserver"]

logger = logging.getLogger(__name__)


def _quiet[**P](report: Callable[P, None]) -> Callable[P, None]:
    """계측이 턴을 끊으면 안 됩니다. 실패는 debug 로만 남깁니다."""

    @wraps(report)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            report(*args, **kwargs)
        except Exception as error:  # noqa: BLE001
            logger.debug("채팅 턴 지표를 남기지 못했습니다: error_type=%s", type(error).__name__)

    return guarded


class ChatTurnObserver(TurnObserver):
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._running: Callable[[], int] = lambda: 0
        self._capacity: int | None = None
        self._stop_lag = meter.create_histogram("heymoa.chat.turn.stop_lag", unit="ms")
        """취소 키를 본 때부터 생성이 멈춘 때까지입니다. 감시 주기만큼의 대기는 안 들어갑니다."""
        self._end = meter.create_counter("heymoa.chat.turn.end")
        self._watch_failure = meter.create_counter("heymoa.chat.turn.cancel_watch_failure")
        meter.create_observable_gauge("heymoa.chat.turn.running", callbacks=[self._observe_running])
        meter.create_observable_gauge(
            "heymoa.chat.turn.capacity", callbacks=[self._observe_capacity]
        )
        # 처음 일어나는 일이 증가분으로 안 잡히는 일을 막으려고 0 으로 먼저 올립니다.
        for reason in TURN_END_REASONS:
            self._end.add(0, {"reason": reason})
        self._watch_failure.add(0)

    @_quiet
    def bind(self, running: Callable[[], int], capacity: int | None) -> None:
        self._running = running
        self._capacity = capacity

    @_quiet
    def ended(self, reason: TurnEnd) -> None:
        self._end.add(1, {"reason": reason})

    @_quiet
    def stopped(self, lag_seconds: float) -> None:
        self._stop_lag.record(lag_seconds * 1000)

    @_quiet
    def watch_failed(self) -> None:
        self._watch_failure.add(1)

    def _observe_running(self, options: CallbackOptions) -> Iterable[Observation]:
        return [Observation(self._running())]

    def _observe_capacity(self, options: CallbackOptions) -> Iterable[Observation]:
        return [] if self._capacity is None else [Observation(self._capacity)]
