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
        )

    assert "run_key=run_1" in caplog.text
    assert "call=detect" in caplog.text
    assert "provider_request_id=resp_1" in caplog.text
    assert "model_ms=1250" in caplog.text
    assert "input_tokens=100" in caplog.text
    assert "cache_read_tokens=40" in caplog.text
    assert "cache_write_tokens=10" in caplog.text
    assert "reasoning_tokens=20" in caplog.text
    assert "output_tokens=30" in caplog.text
    assert meter.histograms["heymoa.live_context.model.duration"].calls == [
        (1250, {"call": "detect", "outcome": "ok"})
    ]
    assert meter.counters["heymoa.live_context.model.call"].calls == [
        (1, {"call": "detect", "outcome": "ok"})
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


def test_사용량을_못_읽은_호출을_같은_줄에서_가른다(caplog: Any) -> None:
    """`service_tier` 를 다시 켜면 details 키에만 접두사가 붙어 캐시가 조용히 0 이 됩니다.

    live 는 `TurnMetrics` 를 안 써서 실행 단위 계수가 안 닿습니다. 판정이 여기 없으면
    함정이 나는 자리에만 계측이 없습니다.
    """
    observer = LiveClassifierObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.completed(
            run_key="run_1",
            call="detect",
            model_version="gpt-test/low",
            model_ms=10,
            usage={"input_tokens": 100, "input_token_details": {"flex_cache_read": 40}},
            provider_request_id="gen-1",
        )

    assert "usage_unreadable=True" in caplog.text


def test_다_읽은_호출은_결손이_아니다(caplog: Any) -> None:
    observer = LiveClassifierObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.completed(
            run_key="run_1",
            call="detect",
            model_version="gpt-test/low",
            model_ms=10,
            usage={"input_tokens": 100, "input_token_details": {"cache_read": 40}},
            provider_request_id="gen-1",
        )

    assert "usage_unreadable=False" in caplog.text
