"""채팅 턴의 중지 지연·끝난 이유·실행 중 턴 수 지표(APP-880). 관측자는 진짜, 스트림은 대역입니다."""

import asyncio
import time
from collections.abc import AsyncGenerator, Collection, Mapping
from typing import Any

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, NumberDataPoint

from heymoa.application.dto.turn_events import TextDelta, TurnEvent, TurnFinished
from heymoa.application.interfaces.chat.turn_observer import TURN_END_REASONS
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.infrastructure.observability.chat_turns import ChatTurnObserver
from tests.doubles.ports import Stream

TURN = "0K9TURN000001"
CHAT = "0K9CHAT000001"


def _wire(event: TurnEvent) -> tuple[str, str]:
    return ("token", event.delta) if isinstance(event, TextDelta) else ("message_end", "")


class _Metrics:
    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        self.provider = MeterProvider(metric_readers=[self.reader])
        self.observer = ChatTurnObserver(self.provider.get_meter("test"))

    def _points(self, name: str) -> list[Any]:
        data = self.reader.get_metrics_data()
        return [
            point
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == name
            for point in metric.data.data_points
        ]

    def ends(self) -> dict[str, int]:
        return {
            point.attributes["reason"]: int(point.value)
            for point in self._points("heymoa.chat.turn.end")
        }

    def value(self, name: str) -> int | None:
        points = self._points(name)
        return int(points[0].value) if points and isinstance(points[0], NumberDataPoint) else None

    def stop_lags(self) -> int:
        return sum(point.count for point in self._points("heymoa.chat.turn.stop_lag"))

    def detect_lags(self) -> dict[str, int]:
        return {
            point.attributes["path"]: point.count
            for point in self._points("heymoa.chat.turn.cancel_detect_lag")
        }

    def watch_failures(self) -> dict[str, int]:
        return {
            point.attributes["path"]: int(point.value)
            for point in self._points("heymoa.chat.turn.cancel_watch_failure")
        }


@pytest.fixture
def metrics() -> _Metrics:
    return _Metrics()


async def _stalled() -> AsyncGenerator[TurnEvent, None]:
    yield TextDelta("가")
    await asyncio.Event().wait()


async def _settled(runs: TurnRunService) -> None:
    while runs.running:  # noqa: ASYNC110
        await asyncio.sleep(0)


def _runs(stream: Stream, metrics: _Metrics, **options: Any) -> TurnRunService:
    options.setdefault("turn_timeout_seconds", 60.0)
    options.setdefault("sweep_seconds", 0.01)
    return TurnRunService(stream, _wire, observer=metrics.observer, **options)


def test_시작_직후_모든_끝난_이유와_감시_실패가_0_으로_보인다(metrics: _Metrics) -> None:
    assert metrics.ends() == dict.fromkeys(TURN_END_REASONS, 0)
    assert metrics.watch_failures() == {"notify": 0, "sweep": 0}
    assert metrics.value("heymoa.chat.turn.running") == 0


async def test_알림으로_중지하면_stopped_notify_와_두_지연이_남는다(metrics: _Metrics) -> None:
    stream = Stream()
    runs = _runs(stream, metrics, sweep_seconds=60.0)

    async with runs.watching():
        runs.start(_stalled(), turn_id=TURN, chat_id=CHAT)
        while not stream.entries:  # noqa: ASYNC110
            await asyncio.sleep(0)
        stream.notify(TURN, int(time.time() * 1000))
        await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.stop_lags() == 1
    assert metrics.detect_lags() == {"notify": 1}
    assert metrics.ends()["stopped_notify"] == 1


async def test_알림을_놓치면_주기_확인이_stopped_sweep_으로_끊는다(metrics: _Metrics) -> None:
    """키 값이 시각이 아니면(옛 server 의 `1`) 감지 지연은 안 남깁니다."""
    stream = Stream()
    runs = _runs(stream, metrics)

    async with runs.watching():
        runs.start(_stalled(), turn_id=TURN, chat_id=CHAT)
        while not stream.entries:  # noqa: ASYNC110
            await asyncio.sleep(0)
        stream.cancelled.add(TURN)
        await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.ends()["stopped_sweep"] == 1
    assert metrics.detect_lags() == {}


async def test_쓰기가_먼저_중지를_알면_stopped_write_이고_지연은_안_남긴다(
    metrics: _Metrics,
) -> None:
    stream = Stream()
    stream.cancelled.add(TURN)
    runs = TurnRunService(
        stream, _wire, sweep_seconds=60.0, turn_timeout_seconds=60.0, observer=metrics.observer
    )

    runs.start(_stalled(), turn_id=TURN, chat_id=CHAT)
    await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.ends()["stopped_write"] == 1
    assert metrics.stop_lags() == 0


async def test_상한을_넘기면_timeout_이_오른다(metrics: _Metrics) -> None:
    runs = _runs(Stream(), metrics, turn_timeout_seconds=0.05)

    runs.start(_stalled(), turn_id=TURN, chat_id=CHAT)
    await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.ends()["timeout"] == 1


async def test_끝까지_돌면_completed_이고_스트림이_죽으면_failed_이다(metrics: _Metrics) -> None:
    runs = _runs(Stream(), metrics)
    runs.start(_one(), turn_id=TURN, chat_id=CHAT)
    await _settled(runs)
    broken = _runs(Stream(breaks=True), metrics, terminal_retry=())
    broken.start(_one(), turn_id="T2", chat_id="C2")
    await _settled(broken)

    assert (metrics.ends()["completed"], metrics.ends()["failed"]) == (1, 1)


async def _one() -> AsyncGenerator[TurnEvent, None]:
    yield TurnFinished("m", "가")


async def test_취소_키_조회가_실패하면_주기_확인_실패가_오른다(metrics: _Metrics) -> None:
    class _Blind(Stream):
        async def cancelled_among(self, turn_ids: Collection[str]) -> Mapping[str, int | None]:
            raise ConnectionError("Valkey")

    runs = _runs(_Blind(), metrics, turn_timeout_seconds=0.1)
    async with runs.watching():
        runs.start(_stalled(), turn_id=TURN, chat_id=CHAT)
        await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.watch_failures()["sweep"] >= 1


async def test_동시_턴을_돌리면_실행_중_턴_수가_입장_수와_같고_상한이_보인다(
    metrics: _Metrics,
) -> None:
    stream = Stream()
    runs = _runs(stream, metrics, capacity=5, admission_wait=0.0)
    for i in range(3):
        await runs.admit(_stalled(), turn_id=f"T{i}", chat_id=f"C{i}")

    assert metrics.value("heymoa.chat.turn.running") == 3
    assert metrics.value("heymoa.chat.turn.capacity") == 5

    stream.cancelled.update({"T0", "T1", "T2"})
    await asyncio.wait_for(_settled(runs), timeout=1)

    assert metrics.value("heymoa.chat.turn.running") == 0
