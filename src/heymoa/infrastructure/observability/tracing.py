"""Langfuse 콜백 배선.

**키가 곧 스위치입니다.** 키를 안 넣은 환경에서 켜면 경고만 뜨고 아무것도 안 보내므로,
별도 플래그를 두지 않고 키의 유무로 가릅니다.

**이 배선이 없으면 trace가 하나도 안 남습니다.** 실행이 `metadata`에 무엇을 실어도
받아 보낼 곳이 없으면 그냥 버려집니다.
"""

from collections.abc import Callable
from typing import Any

from heymoa.infrastructure.config.settings import ObservabilitySettings

__all__ = ["Callbacks", "build_callback_factory", "flush"]

type Callbacks = Callable[[], list[Any]]
"""실행마다 콜백 목록을 새로 내는 것입니다."""


def build_callback_factory(settings: ObservabilitySettings) -> Callbacks:
    """키가 없으면 빈 목록을, 있으면 **실행마다 새 핸들러**를 내는 팩토리입니다.

    연결은 기동 때 한 번 열고 핸들러만 실행마다 만듭니다. **핸들러를 나눠 쓰면 동시에
    도는 두 실행이 서로의 trace를 집습니다.** 예외도 안 나고 숫자만 조용히 틀립니다.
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


def flush() -> None:
    """종료 시 안 보낸 trace를 밀어냅니다. 클라이언트가 초기화되지 않았어도 조용히 넘어갑니다."""
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:  # noqa: S110 — 종료 경로입니다. 여기서 로그를 남겨도 볼 사람이 없습니다.
        pass
