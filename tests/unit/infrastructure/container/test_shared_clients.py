"""한 벌이어야 하는 클라이언트를 조립이 새로 만들지 않고 받은 것을 꽂는가.

벌마다 httpx 풀을 따로 만들고 아무도 닫지 않아, 조립이 받은 것을 그대로 쓰는지가 전부입니다.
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
from heymoa.infrastructure.container.live_lanes import build_judge_client, live_dispatch, live_index
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.database import database_for

_DATABASE = database_for("postgresql+psycopg://x:y@localhost:5432/z")

TOKEN = "not-a-secret"  # noqa: S105 — 조립만 지나가면 되는 자리 표시입니다
POLICIES = load_policies()
SETTINGS = Settings(
    database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
    llm=LlmSettings(LLM_API_KEY="k", GATEWAY_BASE_URL="http://gateway/v1"),
    server=ServerSettings(SERVER_BASE_URL="http://server:8080", INTERNAL_API_TOKEN=TOKEN),
    runtime=RuntimeSettings(),
    observability=ObservabilitySettings(),
    stream=StreamSettings(),
)
EMBEDDINGS = cast(Any, object())


def _engine() -> Any:
    return create_engine(SETTINGS.database.url, SETTINGS.database, POLICIES.database)


def test_색인_작업은_받은_임베딩을_씁니다() -> None:
    worker = live_index(
        POLICIES, _engine(), httpx.AsyncClient(), database=_DATABASE, embeddings=EMBEDDINGS
    )
    assert cast(Any, worker)._service._index._embeddings is EMBEDDINGS


def test_실시간_cycle_은_받은_판정_클라이언트를_씁니다() -> None:
    """Jev 가 새 명제를 거르는 배포(`judge_source: jev`)에서 봅니다."""
    client = httpx.AsyncClient()
    precision = POLICIES.live.precision_judge.model_copy(update={"judge_source": "jev"})
    worker, _ = live_dispatch(
        SETTINGS,
        dataclasses.replace(
            POLICIES,
            lane=POLICIES.lane.model_copy(update={"judge_enabled": True}),
            live=POLICIES.live.model_copy(update={"precision_judge": precision}),
        ),
        _engine(),
        httpx.AsyncClient(),
        cast(Any, None),
        cast(Any, None),
        cast(Any, None),
        database=_DATABASE,
        embeddings=EMBEDDINGS,
        judge_client=client,
        tracing=list,
    )
    assert cast(Any, worker)._service._executor._judge._client is client


def test_판정자를_끈_배포는_판정_클라이언트를_안_만듭니다() -> None:
    lane = POLICIES.lane.model_copy(update={"judge_enabled": False})
    assert build_judge_client(SETTINGS, dataclasses.replace(POLICIES, lane=lane)) is None
