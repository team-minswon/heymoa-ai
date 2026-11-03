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


def _fields(caplog: Any) -> dict[str, str]:
    """호출 한 줄을 `이름=값` 사전으로 되돌립니다. 대시보드가 읽는 모양 그대로 봅니다."""
    line = caplog.records[-1].getMessage().removeprefix("실시간 classifier 호출: ")
    return dict(part.split("=", 1) for part in line.split() if "=" in part)


def test_실패한_호출의_결손은_에러로_갈린다(caplog: Any) -> None:
    """**실패한 호출에 사용량이 없는 것은 당연합니다.**

    결손 수를 세는 쪽이 이것을 파서 결손으로 읽으면 안 됩니다. 같은 줄의 `outcome` 이
    갈라 주는 것이 유일한 근거라, 둘이 한 줄에 같이 있어야 합니다.
    """
    observer = LiveClassifierObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.failed(
            run_key="run_1",
            call="detect",
            model_version="gpt-test/low",
            model_ms=10,
            error=TimeoutError("모델이 안 답했습니다"),
        )

    got = _fields(caplog)

    assert (got["usage_unreadable"], got["outcome"]) == ("True", "error")


def test_막힌_호출은_끝난_이유와_provider_를_남긴다(caplog: Any) -> None:
    """차단이 provider 하나에 몰리는지를 이 줄로 가립니다(APP-1482)."""
    observer = LiveClassifierObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.failed(
            run_key="run_1",
            call="context",
            model_version="gpt-test/low",
            model_ms=10,
            error=RuntimeError("blocked"),
            finish_reason="content_filter",
            provider="Azure",
        )

    got = _fields(caplog)

    assert (got["finish_reason"], got["provider"]) == ("content_filter", "Azure")


class _BrokenCounter(Counter):
    def add(self, value: int, attributes: dict[str, Any]) -> None:
        raise RuntimeError("계수기가 죽었습니다")


class _BrokenMeter(RecordingMeter):
    def create_counter(self, name: str, **_: object) -> Counter:
        counter = _BrokenCounter()
        self.counters[name] = counter
        return counter


def test_계수기가_터져도_분류를_안_끊는다(caplog: Any) -> None:
    """관측이 본 기능을 끊으면 계측을 붙인 것이 손해입니다. 삼키고 흔적만 남깁니다."""
    observer = LiveClassifierObserver(cast(Meter, _BrokenMeter()))

    with caplog.at_level(logging.DEBUG):
        observer.completed(
            run_key="run_1",
            call="detect",
            model_version="gpt-test/low",
            model_ms=10,
            usage={"input_tokens": 100},
            provider_request_id="gen-1",
        )

    assert "실시간 classifier 지표를 남기지 못했습니다" in caplog.text
