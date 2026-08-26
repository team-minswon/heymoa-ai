import asyncio
from typing import cast

import httpx

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.infrastructure.config.settings import (
    DatabaseSettings,
    LlmSettings,
    ObservabilitySettings,
    RuntimeSettings,
    ServerSettings,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.lanes import live_dispatch
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.engine import create_engine


async def test_빈_discovery_tick을_반복하고_취소하면_task가_끝난다(migrated: str) -> None:
    called = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/notes/transcript-cursors"
        called.set()
        return httpx.Response(
            200,
            json={"success": True, "data": {"notes": []}, "error": None},
        )

    engine = create_engine(migrated)
    server = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    settings = Settings(
        DatabaseSettings(DATABASE_URL=migrated),
        LlmSettings(),
        ServerSettings(),
        RuntimeSettings(LIVE_CONTEXT_POLL_INTERVAL_SECONDS=60),
        ObservabilitySettings(),
    )
    worker = live_dispatch(
        settings,
        engine,
        server,
        cast(ContextClassifier, object()),
        TiktokenCodec(),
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
