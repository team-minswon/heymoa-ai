"""배치 게이트가 관계 스위치와 무관한가.

관계 판정은 분류 cycle 밖 흐름에서 돌아 배치 크기가 관계 호출 수를 정하지 않습니다.
조립이 스위치로 게이트를 다시 고르면 관계를 켠 배포만 배치 대기가 늘어납니다.
"""

from datetime import timedelta
from typing import Any, cast

import httpx

from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LiveSettings,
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


def _gate(*, relations: bool) -> tuple[int, timedelta]:
    """**조립을 실제로 지납니다.** 서비스가 받은 문턱을 봅니다."""
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
        live=LiveSettings(LIVE_RELATIONS_ENABLED=relations),
    )
    worker = live_dispatch(
        settings,
        POLICIES,
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        registry=registry_for(_DATABASE, cast(Any, None)),
        judge_client=build_judge_client(settings.llm, POLICIES),
    )
    deps = cast(Any, worker)._service._note._gate
    return deps.token_threshold, deps.time_threshold


def test_관계_스위치와_상관없이_같은_게이트로_돕니다() -> None:
    assert _gate(relations=True) == _gate(relations=False)
