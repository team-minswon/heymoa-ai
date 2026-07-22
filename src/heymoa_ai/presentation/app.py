"""FastAPI 앱.

내부 전용이라 CORS 미들웨어를 붙이지 않습니다. 브라우저는 heymoa-server를 거쳐서만 옵니다.
인증도 없습니다. 서비스 간 인증은 이번 범위에서 빠졌습니다(상위 스펙 §2).
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import create_engine, create_session_factory, psycopg_url
from heymoa_ai.infrastructure.llm import build_chat_model
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore
from heymoa_ai.infrastructure.tracing import build_tracing_callbacks, flush_tracing
from heymoa_ai.presentation.api import agent_chats, analyses, health
from heymoa_ai.presentation.di import (
    build_analysis_queue,
    build_http_client,
    build_send_chat_message,
    build_server_client,
)
from heymoa_ai.presentation.errors import hide_default_422, validation_error_handler

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. 로그 수집기가 없어서 JSON으로 가면 읽기만 나빠집니다."""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """엔진 생성은 커넥션을 열지 않습니다. DB가 죽어 있어도 기동은 됩니다."""
    settings: Settings = app.state.settings
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    client = build_http_client(settings, app.state.transport_override)
    app.state.http_client = client
    callbacks = build_tracing_callbacks(settings)
    analyzer = app.state.analyzer_override or LangGraphAnalyzer(
        build_chat_model(settings), callbacks
    )
    store = PgResultStore(app.state.session_factory)
    queue = build_analysis_queue(settings, analyzer, client, store)
    app.state.queue = queue
    await queue.start()

    server_client = build_server_client(settings, app.state.server_transport_override)
    app.state.server_client = server_client
    # checkpointer는 SQLAlchemy가 아니라 psycopg에 직접 붙습니다 — 방언을 떼야 읽습니다.
    async with AsyncPostgresSaver.from_conn_string(psycopg_url(settings.database_url)) as saver:
        # ponytail: 단일 인스턴스 전제입니다. 인스턴스가 둘 이상이면 배포 스텝으로 옮깁니다.
        # LangGraph가 `checkpoint_migrations`로 자기 버전을 관리해서 멱등합니다.
        await saver.setup()
        app.state.send_chat_message = build_send_chat_message(
            settings,
            app.state.chat_model_override or build_chat_model(settings),
            server_client,
            saver,
            callbacks,
        )
        try:
            yield
        finally:
            await queue.stop()
            await server_client.aclose()
            await client.aclose()
            await engine.dispose()
            flush_tracing()  # 컨테이너가 내려갈 때 안 보낸 trace가 남습니다.


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    # 레벨을 따로 세우는 이유 — `basicConfig`는 루트에 핸들러가 이미 있으면 아무것도 안 합니다.
    # pytest가 핸들러를 붙여둔 상태에서도 레벨은 적용돼야 합니다.
    # 지금은 진입점이 `create_app` 하나뿐이라 이걸로 충분합니다. 채팅 agent 때문에
    # 이 함수를 거치지 않는 워커나 CLI가 생기면, 그쪽엔 로그 설정이 없어서 이 방식이 깨집니다.
    logging.basicConfig(format=LOG_FORMAT)
    logging.getLogger().setLevel(settings.log_level)

    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
        lifespan=lifespan,
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.state.settings = settings
    app.state.analyzer_override = None
    app.state.transport_override = None
    # 채팅은 실제 heymoa-server와 LLM에 붙습니다. 테스트가 둘 다 갈아끼울 자리입니다.
    app.state.server_transport_override = None
    app.state.chat_model_override = None
    hide_default_422(app)
    app.include_router(health.router)
    app.include_router(analyses.router)
    app.include_router(agent_chats.router)
    return app


app = create_app()
