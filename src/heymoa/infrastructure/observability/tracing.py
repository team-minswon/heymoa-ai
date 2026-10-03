"""Langfuse 콜백.

키가 있으면 붙이고 없으면 안 붙입니다. 키 없이 켜면 아무것도 안 보내면서 경고만 뜨기에,
켜는 스위치를 따로 두지 않습니다.

여기가 비면 trace가 하나도 안 남습니다.
"""

from collections.abc import Callable
from typing import Any

from heymoa.infrastructure.config.settings import ObservabilitySettings

__all__ = ["Callbacks", "build_callback_factory", "flush"]

type Callbacks = Callable[[], list[Any]]
"""부를 때마다 새 콜백 목록을 냅니다."""


def build_callback_factory(settings: ObservabilitySettings) -> Callbacks:
    """실행마다 새 핸들러를 내는 팩토리입니다. 키가 없으면 빈 목록을 냅니다.

    핸들러를 여러 실행이 나눠 쓰면 서로의 trace를 집습니다. 오류는 안 나고 숫자만 틀립니다.
    """
    if not settings.tracing_enabled:
        return list

    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    class _TokensOnLoop(CallbackHandler):
        """조각 콜백만 루프에서 바로 부릅니다. 동기 콜백은 langchain 이 사건마다 스레드 풀로
        넘기는데, 조각은 턴당 수백 개고 하는 일은 첫 조각 시각을 적는 것뿐입니다.

        시작 · 끝 콜백은 그대로 둡니다. OTel 컨텍스트를 붙이는 자리라 루프에서 돌리면 그 span 이
        우리 태스크의 부모가 됩니다."""

        async def on_llm_new_token(self, token: Any, **kwargs: Any) -> None:
            super().on_llm_new_token(token, **kwargs)

    # 연결은 기동 때 한 번만 엽니다. 아래 핸들러가 이것을 찾아 씁니다.
    # 전역 provider 를 나눠 쓰면 LLM 입출력이 실린 span 이 Grafana OTLP 로도 나가 초당 수신
    # 한도(500KB)에 걸립니다. 전역 샘플러는 그대로 둡니다 — SDK 가 점수를 낼지 그것으로 정합니다.
    Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
        mask=_summarize_graph_state,
        tracer_provider=TracerProvider(
            resource=Resource.create({"langfuse.environment": settings.langfuse_environment})
        ),
    )
    return lambda: [_TokensOnLoop()]


def _summarize_graph_state(*, data: Any, **_: Any) -> Any:
    """그래프 노드의 입출력 state 는 대화 전체를 들고 있어 개수만 남깁니다(APP-855).

    콜백이 노드마다 state 를 통째로 직렬화해, 긴 대화에서는 노드 하나가 수 ms 를 씁니다. 표본에서
    빠진 trace 도 직렬화는 하므로 샘플링으로는 줄지 않습니다. 모델 호출 입력은 메시지 목록이라 그대로 둡니다.
    """
    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        return {"messages": len(data["messages"]), "keys": sorted(map(str, data))}
    return data


def flush() -> None:
    """종료할 때 아직 안 보낸 trace를 밀어냅니다. 보낼 것이 없으면 넘어갑니다."""
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:  # noqa: S110 — 종료 경로라 여기서 실패해도 할 수 있는 것이 없습니다.
        pass
