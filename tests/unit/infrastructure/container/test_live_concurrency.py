"""동시 실행 상한이 커넥션 풀 안에 머무는가.

**설정만 보면 안 걸립니다.** 서비스는 받은 값을 그대로 쓰고, 자르는 것은 조립입니다.
자르기가 빠지면 회의들이 풀을 다 먹고 원장 쓰기가 커넥션을 기다리는데, 그 쓰기가 끝나야
lock 이 풀려서 실시간·채팅·분석이 함께 멈춥니다.
"""

from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.lanes import SAFE_LIVE_CONCURRENCY, live_dispatch
from heymoa.infrastructure.persistence.engine import POOL_CAPACITY, create_engine

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다


def _limit(configured: int) -> int:
    """**조립을 실제로 지납니다.** helper 만 재면 조립에서 그것을 빼도 안 걸립니다."""
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(LIVE_CONTEXT_MAX_CONCURRENCY=configured),
        observability=ObservabilitySettings(),
    )
    engine = create_engine(settings.database.url)
    worker = live_dispatch(
        settings,
        engine,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
    )
    return int(cast(Any, worker)._service._limiter.total_tokens)


def test_조립이_풀보다_큰_설정을_자릅니다() -> None:
    assert _limit(POOL_CAPACITY * 10) == SAFE_LIVE_CONCURRENCY


def test_조립이_풀_안의_설정은_그대로_씁니다() -> None:
    assert _limit(1) == 1


def test_상한은_회의당_두_커넥션을_써도_풀을_안_넘습니다() -> None:
    """회의 하나가 lock 하나와 원장 쓰기 하나를 씁니다."""
    assert SAFE_LIVE_CONCURRENCY * 2 < POOL_CAPACITY
