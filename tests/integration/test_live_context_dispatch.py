import asyncio
from typing import Any, cast

import httpx

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
    StreamSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.live_lanes import live_dispatch
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.database import database_for
from tests.factories.policies import BUDGET, POOL

SETTINGS = Settings(
    database=DatabaseSettings(DATABASE_URL="postgresql+psycopg://x:y@localhost:5432/z"),
    llm=LlmSettings(LLM_API_KEY="k"),
    server=ServerSettings(
        SERVER_BASE_URL="http://server:8080",
        INTERNAL_API_TOKEN="t",  # noqa: S106 — 통합 검사용 더미입니다
    ),
    # 분류 cycle 의 discovery 만 봅니다. 관계 흐름은 판정 모델을 세워야 해서 끕니다.
    runtime=RuntimeSettings(LIVE_RELATIONS_ENABLED=False),
    observability=ObservabilitySettings(),
    stream=StreamSettings(),
)


async def test_빈_discovery_tick을_반복하고_취소하면_task가_끝난다(migrated: str) -> None:
    called = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/notes/transcript-cursors"
        called.set()
        return httpx.Response(
            200,
            json={"success": True, "data": {"notes": []}, "error": None},
        )

    engine = create_engine(migrated, POOL, BUDGET)
    server = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    worker, _ = live_dispatch(
        SETTINGS,
        load_policies(),
        engine,
        server,
        cast(ContextClassifier, object()),
        TiktokenCodec(),
        cast(Any, None),
        database=database_for(migrated),
        embeddings=cast(Any, None),
        judge_client=None,
        tracing=list,
    )
    task = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(called.wait(), timeout=2)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await server.aclose()
        await engine.dispose()

    assert task.cancelled()
