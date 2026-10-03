"""키가 곧 스위치입니다 — 있을 때만 Langfuse 콜백이 붙습니다."""

import inspect

import pytest
from langfuse import get_client
from langfuse._client.resource_manager import LangfuseResourceManager
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from heymoa.infrastructure.config.settings import ObservabilitySettings
from heymoa.infrastructure.observability.tracing import build_callback_factory, flush


def test_공개_키가_없으면_빈_목록이다() -> None:
    settings = ObservabilitySettings(langfuse_public_key=SecretStr(""))

    assert build_callback_factory(settings)() == []


def test_공개_키가_있으면_핸들러가_하나_붙는다() -> None:
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    assert len(build_callback_factory(settings)()) == 1


def test_턴마다_다른_핸들러를_준다() -> None:
    """**핸들러를 나눠 쓰면 `last_trace_id`가 남의 턴을 가리킵니다.**

    동시에 도는 두 턴이 같은 핸들러를 보면 지연 점수가 엉뚱한 trace에 붙고, 예외도 안 나서
    숫자만 조용히 틀립니다. 그래서 목록이 아니라 팩토리입니다.
    """
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
    factory = build_callback_factory(settings)

    assert factory()[0] is not factory()[0]


def test_조각_콜백은_스레드_풀을_거치지_않는다() -> None:
    """langchain 은 동기 콜백을 사건마다 스레드 풀로 넘깁니다. 조각은 턴당 수백 개라 그 왕복이
    운영 채팅 CPU 를 먹습니다. 코루틴이면 루프에서 바로 부릅니다."""
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    handler = build_callback_factory(settings)()[0]

    assert inspect.iscoroutinefunction(handler.on_llm_new_token)


def test_시작과_끝_콜백은_지금처럼_복사한_컨텍스트에서_돈다() -> None:
    """시작 콜백이 OTel 컨텍스트를 붙입니다. 루프에서 바로 돌리면 그 span 이 우리 태스크의 부모가
    되어 Tempo trace 가 Langfuse 에만 있는 span 을 가리킵니다."""
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    handler = build_callback_factory(settings)()[0]

    assert (handler.run_inline, inspect.iscoroutinefunction(handler.on_chain_start)) == (
        False,
        False,
    )


def test_클라이언트가_없어도_flush는_안_터진다() -> None:
    flush()


def test_Langfuse_span은_Langfuse_로만_가고_전역_exporter_는_일반_span_만_받는다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**전역 provider 를 나눠 쓰면 LLM 입출력 속성이 Grafana Tempo 로도 나갑니다.**

    opentelemetry-instrument 가 만든 전역 provider 의 OTLP exporter 는 바이트 속도 한도(초당
    500KB)가 있어서, 입출력이 실린 span 이 몰리면 429 로 버려집니다. Langfuse span 은 자기
    provider 로만 가고, 다른 계측(httpx 등)의 span 은 전역 provider 로 그대로 가야 합니다.
    """
    LangfuseResourceManager.reset()
    global_exporter = InMemorySpanExporter()
    global_provider = TracerProvider()
    global_provider.add_span_processor(SimpleSpanProcessor(global_exporter))
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: global_provider)
    build_callback_factory(
        ObservabilitySettings(
            langfuse_public_key=SecretStr("pk-lf-test"),
            langfuse_secret_key=SecretStr("sk-lf-test"),
            langfuse_base_url="http://127.0.0.1:9",
        )
    )
    client = get_client()
    langfuse_exporter = InMemorySpanExporter()
    resources = client._resources  # noqa: SLF001 — SDK 가 provider 를 이 필드로만 보인다
    assert resources is not None
    assert resources.tracer_provider is not None
    resources.tracer_provider.add_span_processor(SimpleSpanProcessor(langfuse_exporter))

    with client.start_as_current_observation(name="llm-call", as_type="generation", input="입력"):
        pass
    with trace.get_tracer("httpx-like").start_as_current_span("GET"):
        pass

    assert (
        [span.name for span in global_exporter.get_finished_spans()],
        [span.name for span in langfuse_exporter.get_finished_spans()],
    ) == (["GET"], ["llm-call"])


def test_그래프_state_입출력은_메시지_개수로_요약합니다() -> None:
    from heymoa.infrastructure.observability.tracing import _summarize_graph_state

    state = {"messages": [object(), object(), object()], "turn_id": "t1"}
    assert _summarize_graph_state(data=state) == {"messages": 3, "keys": ["messages", "turn_id"]}


def test_모델_호출_입력인_메시지_목록은_그대로_둡니다() -> None:
    from heymoa.infrastructure.observability.tracing import _summarize_graph_state

    messages = [{"role": "user", "content": "배포 일정"}]
    assert _summarize_graph_state(data=messages) is messages
