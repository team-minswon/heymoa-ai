import logging
from typing import Any, cast

from opentelemetry.metrics import Meter

from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver


class Counter:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def add(self, value: int, attributes: dict[str, Any]) -> None:
        self.calls.append((value, attributes))


class Histogram:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def record(self, value: int, attributes: dict[str, Any]) -> None:
        self.calls.append((value, attributes))


class RecordingMeter:
    def __init__(self) -> None:
        self.counters: dict[str, Counter] = {}
        self.histograms: dict[str, Histogram] = {}

    def create_counter(self, name: str, **_: object) -> Counter:
        counter = Counter()
        self.counters[name] = counter
        return counter

    def create_histogram(self, name: str, **_: object) -> Histogram:
        histogram = Histogram()
        self.histograms[name] = histogram
        return histogram


def test_OpenAI_usage를_호출별_시간과_토큰으로_남긴다(
    caplog: Any,
) -> None:
    meter = RecordingMeter()
    observer = LiveClassifierObserver(cast(Meter, meter))

    with caplog.at_level(logging.INFO):
        observer.completed(
            run_key="run_1",
            call="detect",
            model_version="gpt-test/low",
            model_ms=1250,
            usage={
                "input_tokens": 100,
                "input_token_details": {
                    "cache_read": 40,
                    "cache_creation": 10,
                },
                "output_tokens": 30,
                "output_token_details": {"reasoning": 20},
            },
            provider_request_id="resp_1",
            provider_service_tier="priority",
        )

    assert "run_key=run_1" in caplog.text
    assert "call=detect" in caplog.text
    assert "provider_request_id=resp_1" in caplog.text
    assert "provider_service_tier=priority" in caplog.text
    assert "model_ms=1250" in caplog.text
    assert "input_tokens=100" in caplog.text
    assert "cache_read_tokens=40" in caplog.text
    assert "cache_write_tokens=10" in caplog.text
    assert "reasoning_tokens=20" in caplog.text
    assert "output_tokens=30" in caplog.text
    assert meter.histograms["heymoa.live_context.model.duration"].calls == [
        (1250, {"call": "detect", "outcome": "ok", "service_tier": "priority"})
    ]
    assert meter.counters["heymoa.live_context.model.call"].calls == [
        (1, {"call": "detect", "outcome": "ok", "service_tier": "priority"})
    ]
    assert meter.counters["heymoa.live_context.model.token"].calls == [
        (100, {"call": "detect", "token_type": "input"}),
        (40, {"call": "detect", "token_type": "cache_read"}),
        (10, {"call": "detect", "token_type": "cache_write"}),
        (20, {"call": "detect", "token_type": "reasoning"}),
        (30, {"call": "detect", "token_type": "output"}),
    ]


def test_usage가_없어도_모델_성공을_깨지_않는다(caplog: Any) -> None:
    observer = LiveClassifierObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.completed(
            run_key="run_2",
            call="link",
            model_version="gpt-test/low",
            model_ms=100,
            usage=None,
            provider_request_id=None,
        )

    assert "input_tokens=0" in caplog.text
    assert "output_tokens=0" in caplog.text
