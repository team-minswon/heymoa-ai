import logging
from typing import Any, cast

from opentelemetry.metrics import Meter

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.live_dispatch.models import (
    DispatchNoteReport,
    DispatchTickReport,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, BatchGate
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver


class Counter:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def add(self, value: int, attributes: dict[str, Any]) -> None:
        self.calls.append((value, attributes))


class RecordingMeter:
    def __init__(self) -> None:
        self.counters: dict[str, Counter] = {}

    def create_counter(self, name: str, **_: object) -> Counter:
        counter = Counter()
        self.counters[name] = counter
        return counter


class ExplodingCounter:
    def add(self, _value: int, _attributes: dict[str, Any]) -> None:
        raise RuntimeError("metric exporter failure")


class ExplodingMeter:
    def create_counter(self, _name: str, **_: object) -> ExplodingCounter:
        return ExplodingCounter()


def test_note_식별정보는_로그에만_남기고_metric은_저_cardinality로_남긴다(
    caplog: Any,
) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    run_key = parse_tsid("0K9GVJT2C4Q2B")
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                note_id,
                run_key,
                3,
                7,
                BatchGate.TOKEN,
                AttemptStatus.PROCESSED,
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report(report)

    assert str(note_id) in caplog.text
    assert str(run_key) in caplog.text
    assert "from_sequence=3" in caplog.text
    assert "to_sequence=7" in caplog.text
    attributes = meter.counters["heymoa.live_context.note"].calls[0][1]
    assert attributes == {
        "gate": "TOKEN",
        "attempt_status": "PROCESSED",
        "lane_status": "none",
        "lock_missed": False,
        "error_type": "none",
    }
    assert not {"note_id", "run_key", "from_sequence", "to_sequence"} & attributes.keys()


def test_worker_실패는_예외_종류만_남기고_본문은_남기지_않는다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    with caplog.at_level(logging.WARNING):
        observer.failure(RuntimeError("private transcript"))

    assert "RuntimeError" in caplog.text
    assert "private transcript" not in caplog.text
    assert meter.counters["heymoa.live_context.tick_failure"].calls == [
        (1, {"error_type": "RuntimeError"})
    ]


def test_허용되지_않은_error_type은_로그와_metric에_남기지_않는다(
    caplog: Any,
) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                error_type="private transcript payload",
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report(report)

    assert "private transcript payload" not in caplog.text
    attributes = meter.counters["heymoa.live_context.note"].calls[0][1]
    assert attributes["error_type"] == "none"


def test_metric_exporter_실패가_worker_경계로_새지_않는다() -> None:
    observer = LiveDispatchObserver(cast(Meter, ExplodingMeter()))

    observer.report(DispatchTickReport())
    observer.failure(RuntimeError("tick failure"))
