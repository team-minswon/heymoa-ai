"""Langfuse 콜백 배선.

**키가 곧 스위치입니다.** `LANGFUSE_PUBLIC_KEY`가 비어 있으면 아무것도 만들지 않습니다.
키 없이 `CallbackHandler()`를 만들면 stderr로 "Authentication error ... Client will be
disabled" 경고가 뜨기 때문에, 별도 on/off 플래그 대신 키의 유무로 가릅니다.

`langfuse` import를 함수 안에 둔 이유 — 키가 없는 환경(대부분의 테스트·로컬 개발)에서
OpenTelemetry 의존까지 끌어오는 무거운 import를 피하기 위해서입니다.
"""

from collections.abc import Callable
from typing import Any

from heymoa_ai.infrastructure.config import Settings

__all__ = ["build_tracing_callback_factory", "flush_tracing"]


def build_tracing_callback_factory(settings: Settings) -> Callable[[], list[Any]]:
    """공개 키가 없으면 빈 목록을 내는 팩토리, 있으면 **턴마다 새 핸들러**를 내는 팩토리입니다.

    전역 `Langfuse` 클라이언트는 여기서 한 번만 초기화합니다 — `CallbackHandler()`는
    인자를 받지 않고 이 전역 클라이언트를 찾아 씁니다.

    **목록이 아니라 팩토리인 이유는 `last_trace_id` 때문입니다.** 핸들러 하나를 모든 턴이
    나눠 쓰면 그 속성이 "가장 마지막에 만들어진 trace"라, 동시에 도는 두 턴이 서로의
    trace를 집습니다. 그러면 A 턴의 지연 점수가 B 턴의 trace에 붙는데, 예외도 안 나고
    숫자만 조용히 틀립니다. 관측이 거짓말을 하는 것이 관측이 없는 것보다 나쁩니다.

    핸들러 생성은 전역 클라이언트를 참조만 하므로 턴마다 만들어도 비용이 없습니다.
    """
    if not settings.langfuse_public_key.get_secret_value():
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
