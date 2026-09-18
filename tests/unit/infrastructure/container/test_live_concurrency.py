"""동시 실행 상한이 커넥션 풀 안에 머무는가.

**정책만 보면 안 걸립니다.** 서비스는 받은 값을 그대로 쓰고, 자르는 것은 조립입니다.
자르기가 빠지면 회의들이 풀을 다 먹고 원장 쓰기가 커넥션을 기다리는데, 그 쓰기가 끝나야
lock 이 풀려서 실시간·채팅·분석이 함께 멈춥니다.
"""

import dataclasses
from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
    StreamSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.lanes import live_dispatch, proposal_changes
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()


def _limit(configured: int, pool: DatabaseSettings | None = None) -> int:
    """**조립을 실제로 지납니다.** helper 만 재면 조립에서 그것을 빼도 안 걸립니다."""
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    lane = POLICIES.lane.model_copy(update={"max_concurrency": configured})
    database = pool or settings.database
    engine = create_engine(settings.database.url, database)
    worker = live_dispatch(
        settings,
        dataclasses.replace(POLICIES, lane=lane),
        engine,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
        database_capacity=database.capacity,
    )
    return int(cast(Any, worker)._service._limiter.total_tokens)


def test_조립이_풀보다_큰_설정을_자릅니다() -> None:
    capped = _limit(DatabaseSettings().capacity * 10)

    assert capped < DatabaseSettings().capacity


def test_조립이_풀_안의_설정은_그대로_씁니다() -> None:
    assert _limit(1) == 1


def test_잘린_상한은_회의당_두_커넥션을_써도_풀을_안_넘습니다() -> None:
    """회의 하나가 lock 하나와 원장 쓰기 하나를 씁니다."""
    assert _limit(DatabaseSettings().capacity) * 2 < DatabaseSettings().capacity


def test_풀이_작아도_상한이_0이_되지_않습니다() -> None:
    """**0 이면 자르기가 lane 을 세웁니다.** `CapacityLimiter(0)` 은 예외 없이 만들어지고,
    첫 회의가 거기서 영원히 기다려 tick 이 안 끝납니다 — 가드의 목적과 정반대입니다."""
    tiny = DatabaseSettings(pool_size=1, max_overflow=0)

    assert _limit(1, tiny) == 1


def test_피드도_풀보다_큰_설정을_자릅니다() -> None:
    """**피드도 회의마다 잠금 연결을 쥐고 그 안에서 하나를 더 씁니다.** 안 자르면 dispatch 를
    잘라 둔 것이 무의미해집니다."""
    settings = Settings(
        database=DatabaseSettings(
            DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z", pool_size=5, max_overflow=0
        ),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    engine = create_engine(settings.database.url, settings.database)

    worker = proposal_changes(settings, POLICIES, engine, httpx.AsyncClient())

    assert cast(Any, worker)._service._policy.max_concurrency * 2 < settings.database.capacity
