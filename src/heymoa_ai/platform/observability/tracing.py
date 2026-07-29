"""Langfuse 콜백 배선.

**키가 곧 스위치입니다.** 키 없이 `CallbackHandler()`를 만들면 stderr로 경고가 떠서
별도 플래그 대신 키의 유무로 가릅니다. `langfuse` import가 함수 안에 있는 것은 키가 없는
환경에서 OpenTelemetry까지 끌어오지 않으려는 것입니다.
"""

from collections.abc import Callable
from typing import Any

from heymoa_ai.platform.config.settings import ObservabilitySettings

__all__ = ["build_tracing_callback_factory", "flush_tracing"]


def build_tracing_callback_factory(settings: ObservabilitySettings) -> Callable[[], list[Any]]:
    """키가 없으면 빈 목록을, 있으면 **턴마다 새 핸들러**를 내는 팩토리입니다.

    **수명이 둘로 갈립니다.** 전역 `Langfuse` 클라이언트는 여기서 기동 때 한 번만 만들고,
    `CallbackHandler`만 턴마다 만듭니다 — 핸들러는 인자를 안 받고 그 전역 클라이언트를
    찾아 씁니다. 클라이언트 생성까지 팩토리 안으로 옮기면 턴마다 다시 초기화됩니다.

    **목록이 아니라 팩토리인 이유는 `last_trace_id` 때문입니다.** 핸들러를 나눠 쓰면
    동시에 도는 두 턴이 서로의 trace를 집어서, 지연 점수가 엉뚱한 trace에 붙습니다.
    예외도 안 나고 숫자만 조용히 틀립니다.
    """
    if not settings.tracing_enabled:
        return list

    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )
    return lambda: [CallbackHandler()]


def flush_tracing() -> None:
    """종료 시 안 보낸 trace를 밀어냅니다. 클라이언트가 초기화되지 않았어도 조용히 넘어갑니다."""
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:  # noqa: S110 — 종료 경로입니다. 여기서 로그를 남겨도 볼 사람이 없습니다.
        pass
