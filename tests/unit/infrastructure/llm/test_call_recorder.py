"""모델 호출 기록기 — 실제 LangChain 콜백 경로로 프롬프트 라벨과 토큰이 남는지 봅니다."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from heymoa.infrastructure.llm.gateway.call_recorder import ModelCallRecorder
from heymoa.infrastructure.llm.gateway.chat import GatewayChatOpenAI
from heymoa.infrastructure.llm.gateway.cost_tap import CostLedger
from heymoa.infrastructure.llm.prompts.source import ResolvedPrompt, with_prompt_metadata
from heymoa.infrastructure.observability.model.calls import (
    ModelCall,
    ModelCallLabels,
    ModelCallObserver,
)

PROMPT = ResolvedPrompt("chat/note", "지시")
USAGE = {
    "input_tokens": 100,
    "output_tokens": 20,
    "total_tokens": 120,
    "input_token_details": {"cache_read": 60},
}


class _Metrics:
    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        self.spans = InMemorySpanExporter()
        tracing = TracerProvider()
        tracing.add_span_processor(SimpleSpanProcessor(self.spans))
        self.observer = ModelCallObserver(
            MeterProvider(metric_readers=[self.reader]).get_meter("t"), tracing.get_tracer("t")
        )

    def span_version(self) -> Any:
        attributes = self.spans.get_finished_spans()[0].attributes or {}
        return attributes["heymoa.prompt_version"]

    def series(self, name: str) -> dict[tuple[tuple[str, Any], ...], int]:
        data = self.reader.get_metrics_data()
        return {
            tuple(sorted((point.attributes or {}).items())): int(point.value)
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == name and isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }


def _model(recorder: ModelCallRecorder) -> BaseChatModel:
    message = AIMessage("답", usage_metadata=USAGE)
    return FakeMessagesListChatModel(responses=[message], callbacks=[recorder])


class _Failing(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "failing"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        raise RuntimeError("게이트웨이 오류")


async def test_호출이_끝나면_프롬프트_이름_라벨로_센다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer)).ainvoke(
        "질문", config=with_prompt_metadata(None, PROMPT)
    )
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert labels["prompt"] == "chat/note"


async def test_버전은_지표가_아니라_span_에_남는다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer)).ainvoke(
        "질문", config=with_prompt_metadata(None, PROMPT)
    )
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert ("prompt_version" not in labels, metrics.span_version()) == (
        True,
        PROMPT.version.removeprefix("sha256:")[:12],
    )


async def test_캐시_읽기_토큰은_따로_센다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer)).ainvoke(
        "질문", config=with_prompt_metadata(None, PROMPT)
    )
    kinds = {
        dict(key)["kind"]: value for key, value in metrics.series("heymoa.model.tokens").items()
    }
    assert kinds["cache_read"] == 60


async def test_프롬프트_없이_부른_호출은_none_이다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer)).ainvoke("질문")
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert (labels["prompt"], metrics.span_version()) == ("none", "none")


async def test_코드가_만든_지시는_버전을_달지_않는다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer)).ainvoke(
        "질문", config=with_prompt_metadata(None, ResolvedPrompt("", "매번 다른 지시"))
    )
    assert metrics.span_version() == "none"


async def test_실패한_호출은_error_로_센다() -> None:
    metrics = _Metrics()
    with pytest.raises(RuntimeError):
        await _Failing(callbacks=[ModelCallRecorder(metrics.observer)]).ainvoke("질문")
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert labels["outcome"] == "error"


async def test_기록이_실패해도_호출_결과는_돌아온다() -> None:
    class _Broken(ModelCallObserver):
        def start_call(self, labels: ModelCallLabels) -> ModelCall:
            raise RuntimeError("계측 오류")

    answer = await _model(ModelCallRecorder(_Broken())).ainvoke("질문")
    assert answer.content == "답"


async def test_장부에_있는_실비를_그_호출의_비용으로_센다() -> None:
    metrics = _Metrics()
    ledger = CostLedger()
    ledger.record_cost("resp-1", 0.0012)
    message = AIMessage("답", usage_metadata=USAGE, response_metadata={"id": "resp-1"})
    model = FakeMessagesListChatModel(
        responses=[message], callbacks=[ModelCallRecorder(metrics.observer, ledger)]
    )
    await model.ainvoke("질문", config=with_prompt_metadata(None, PROMPT))
    data = metrics.reader.get_metrics_data()
    costs = [
        point.value
        for resource in (data.resource_metrics if data else ())
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if metric.name == "heymoa.model.cost" and isinstance(metric.data, Sum)
        for point in metric.data.data_points
    ]
    assert costs == [0.0012]


async def test_실비를_못_받은_호출은_비용을_올리지_않는다() -> None:
    metrics = _Metrics()
    await _model(ModelCallRecorder(metrics.observer, CostLedger())).ainvoke("질문")
    assert metrics.series("heymoa.model.cost") == {}


async def test_응답_id가_없으면_장부를_건드리지_않는다() -> None:
    metrics = _Metrics()
    ledger = CostLedger()
    ledger.record_cost("resp-other", 0.3)
    await _model(ModelCallRecorder(metrics.observer, ledger)).ainvoke("질문")
    assert ledger.take_cost("resp-other") == 0.3


async def test_끝난_호출과_실패한_호출의_라벨은_남지_않는다() -> None:
    recorder = ModelCallRecorder(_Metrics().observer)
    await _model(recorder).ainvoke("질문")
    with pytest.raises(RuntimeError):
        await _Failing(callbacks=[recorder]).ainvoke("질문")
    assert recorder._started == {}


def test_취소된_호출은_오류가_아니라_cancelled_로_센다() -> None:
    metrics = _Metrics()
    recorder = ModelCallRecorder(metrics.observer)
    run_id = uuid4()
    recorder.on_chat_model_start({}, [[]], run_id=run_id, metadata={})
    recorder.on_llm_error(asyncio.CancelledError(), run_id=run_id)
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert labels["outcome"] == "cancelled"


def test_끝_콜백이_안_와도_라벨은_상한까지만_쌓인다() -> None:
    recorder = ModelCallRecorder(_Metrics().observer)
    for _ in range(1100):
        recorder.on_chat_model_start({}, [[]], run_id=uuid4(), metadata={})
    assert len(recorder._started) == 1024


async def test_실패한_호출은_예외_종류를_error_type_으로_단다() -> None:
    metrics = _Metrics()
    with pytest.raises(RuntimeError):
        await _Failing(callbacks=[ModelCallRecorder(metrics.observer)]).ainvoke("질문")
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert labels["error_type"] == "RuntimeError"


async def test_호출마다_model_call_span_을_떠_있는_span_아래에_연다() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("t")
    observer = ModelCallObserver(MeterProvider().get_meter("t"), tracer)
    with tracer.start_as_current_span("turn"):
        await _model(ModelCallRecorder(observer)).ainvoke(
            "질문", config=with_prompt_metadata(None, PROMPT)
        )
    spans = {span.name: span for span in exporter.get_finished_spans()}
    call, turn = spans["model_call"], spans["turn"]
    assert (
        call.parent.span_id if call.parent else None,
        (call.attributes or {}).get("heymoa.prompt"),
    ) == (
        turn.context.span_id,
        "chat/note",
    )


async def test_떠_있는_span_이_없어도_model_call_span_을_남긴다() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    observer = ModelCallObserver(MeterProvider().get_meter("t"), provider.get_tracer("t"))
    await _model(ModelCallRecorder(observer)).ainvoke("질문")
    assert [span.name for span in exporter.get_finished_spans()] == ["model_call"]


async def test_취소된_ainvoke_는_cancelled_로_센다() -> None:
    """LangChain 의 `agenerate` 는 취소되면 콜백을 안 부릅니다. 게이트웨이 모델 클래스가 대신 부릅니다."""
    metrics = _Metrics()
    model = _SlowGateway(callbacks=[ModelCallRecorder(metrics.observer)])
    task = asyncio.create_task(model.ainvoke("질문"))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.01)
    labels = dict(next(iter(metrics.series("heymoa.model.call"))))
    assert labels["outcome"] == "cancelled"


class _SlowGateway(GatewayChatOpenAI):
    """게이트웨이 모델 클래스의 취소 처리만 봅니다. 응답은 오지 않습니다."""

    async def _agenerate(self, *args: Any, **kwargs: Any) -> ChatResult:
        await asyncio.sleep(10)
        raise NotImplementedError

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(model="test", api_key="test", base_url="http://gateway.test/v1", **kwargs)
