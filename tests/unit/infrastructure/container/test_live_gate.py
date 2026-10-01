"""배치 게이트가 관계 스위치를 따라가는가.

**정책만 보면 안 걸립니다.** 게이트 두 벌은 정책에 있고 고르는 것은 조립입니다.
고르기가 빠지면 관계를 켠 배포가 관계를 끈 게이트(300/20)로 돌아 관계 호출 예산을 넘깁니다.
"""

from datetime import timedelta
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
from heymoa.infrastructure.container.live_lanes import build_judge_client, live_dispatch
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()


def _gate(*, relations: bool) -> tuple[int, timedelta]:
    """**조립을 실제로 지납니다.** 서비스가 받은 문턱을 봅니다."""
    settings = Settings(
        database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
        llm=LlmSettings(LLM_API_KEY="k"),
        server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
        runtime=RuntimeSettings(LIVE_RELATIONS_ENABLED=relations),
        observability=ObservabilitySettings(),
        stream=StreamSettings(),
    )
    worker, _ = live_dispatch(
        settings,
        POLICIES,
        create_engine(settings.database.url, settings.database, POLICIES.database),
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
        embeddings=cast(Any, None),
        judge_client=build_judge_client(settings, POLICIES),
        tracing=list,
    )
    deps = cast(Any, worker)._service._deps
    return deps.token_threshold, deps.time_threshold


def test_관계를_끈_배포는_관계_없는_게이트로_돕니다() -> None:
    assert _gate(relations=False) == (300, timedelta(seconds=20))


def test_관계를_켠_배포는_관계_게이트로_돕니다() -> None:
    assert _gate(relations=True) == (150, timedelta(seconds=30))
