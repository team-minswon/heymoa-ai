"""lane 의 동시 실행 상한이 조립에서 어떻게 서는가.

실시간 cycle 은 겹침을 열린 시도 하나로 막아 연결을 쥐지 않으므로 상한이 연결 풀 크기에 묶이지 않습니다.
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
from heymoa.infrastructure.connections.judge import build_judge_client
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.lanes.live import live_dispatch
from tests.doubles.database import database_for, registry_for

_DATABASE = database_for("postgresql+psycopg://x:y@localhost:5432/z")

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()


def _limit(configured: int) -> int:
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
    worker = live_dispatch(
        settings,
        dataclasses.replace(POLICIES, lane=lane),
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        registry=registry_for(_DATABASE, cast(Any, None)),
        judge_client=build_judge_client(settings.llm, POLICIES),
    )
    return int(cast(Any, worker)._service._limiter.total_tokens)


def test_실시간_동시_실행은_연결_풀_크기에_잘리지_않습니다() -> None:
    """cycle 이 연결을 쥐지 않으므로 상한은 정책 값 그대로입니다. 풀(15)보다 크게 겁니다."""
    assert _limit(150) == 150


def test_열린_시도의_회수_나이는_정책에서_옵니다() -> None:
    lane = POLICIES.lane.model_copy(update={"attempt_stale_seconds": 123.0})
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    policies = dataclasses.replace(POLICIES, lane=lane)
    worker = live_dispatch(
        settings,
        policies,
        httpx.AsyncClient(),
        *(cast(Any, None),) * 2,
        registry=registry_for(_DATABASE, cast(Any, None)),
        judge_client=build_judge_client(settings.llm, POLICIES),
    )

    assert cast(Any, worker)._service._open._stale_after.total_seconds() == 123.0
