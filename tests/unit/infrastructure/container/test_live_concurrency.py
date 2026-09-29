"""동시 실행 상한이 자기 연결 몫 안에 머무는가.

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
from heymoa.infrastructure.container.lanes import (
    build_analysis_running,
    build_judge_client,
    live_dispatch,
)
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()
LIVE_SHARE = POLICIES.database.live_share


def _limit(configured: int, live_share: int = LIVE_SHARE) -> int:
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
    database = POLICIES.database.model_copy(update={"live_share": live_share})
    engine = create_engine(settings.database.url, settings.database, database)
    worker = live_dispatch(
        settings,
        dataclasses.replace(POLICIES, lane=lane, database=database),
        engine,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
        embeddings=cast(Any, None),
        judge_client=build_judge_client(settings, POLICIES),
    )
    return int(cast(Any, worker)._service._limiter.total_tokens)


def test_조립이_몫보다_큰_설정을_자릅니다() -> None:
    assert _limit(LIVE_SHARE * 10) < LIVE_SHARE


def test_조립이_몫_안의_설정은_그대로_씁니다() -> None:
    assert _limit(1) == 1


def test_잘린_상한은_회의당_두_커넥션을_써도_몫을_안_넘습니다() -> None:
    """회의 하나가 lock 하나와 원장 쓰기 하나를 씁니다."""
    assert _limit(LIVE_SHARE) * 2 <= LIVE_SHARE


def test_몫이_작아도_상한이_0이_되지_않습니다() -> None:
    """**0 이면 자르기가 lane 을 세웁니다.** `CapacityLimiter(0)` 은 예외 없이 만들어지고,
    첫 회의가 거기서 영원히 기다려 tick 이 안 끝납니다 — 가드의 목적과 정반대입니다."""
    assert _limit(1, live_share=1) == 1


def test_분석_동시_실행은_분석_몫의_절반입니다() -> None:
    """분석 하나도 잠금 하나와 상태 쓰기 하나를 씁니다."""
    database = POLICIES.database.model_copy(update={"analysis_share": 6})
    engine = create_engine(
        "postgresql+psycopg://x:y@localhost:5432/z", DatabaseSettings(), database
    )
    running = build_analysis_running(engine, database)

    assert int(cast(Any, running)._capacity.total_tokens) == 3
