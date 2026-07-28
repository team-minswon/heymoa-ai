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

from heymoa_ai.infrastructure.analysis.embedding import OpenAIEmbedder
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.chat.approval import InProcessApprovalRegistry
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.db import create_engine, create_session_factory
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.llm import build_chat_model, build_embeddings
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore
from heymoa_ai.infrastructure.store.embeddings import PgEmbeddingStore
from heymoa_ai.infrastructure.tracing import build_tracing_callback_factory, flush_tracing
from heymoa_ai.presentation.api import agent_chats, analyses, health
from heymoa_ai.presentation.di import (
    build_analysis_queue,
    build_checkpoint_pool,
    build_http_client,
    build_send_chat_message,
    build_server_client,
)
from heymoa_ai.presentation.errors import hide_default_422, validation_error_handler

logger = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. 로그 수집기가 없어서 JSON으로 가면 읽기만 나빠집니다."""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """**기동이 DB에 안 묶입니다.** 엔진도 checkpoint 풀도 여기서 커넥션을 열지 않습니다.

    DB 순간 장애에 헬스체크와 분석 접수까지 같이 죽으면 안 됩니다.
    """
    settings: Settings = app.state.settings
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    client = build_http_client(settings, app.state.transport_override)
    app.state.http_client = client
    callback_factory = build_tracing_callback_factory(settings)
    embeddings = build_embeddings(settings)
    store = PgEmbeddingStore(app.state.session_factory)
    embedder = app.state.embedder_override or OpenAIEmbedder(embeddings, store)
    # 모델 override는 분석과 채팅이 같이 씁니다. `analyzer_override`와 다릅니다 —
    # 이건 그래프 배선을 그대로 두고 LLM만 갈아끼웁니다.
    #
    # **추론 강도만 갈라 둡니다** (APP-236). 분석은 배치라 품질이 우선이고, 채팅은 사람이
    # 화면 앞에서 기다립니다. override가 있으면 둘 다 그것을 씁니다 — 테스트가 갈아끼우는
    # 자리라 거기서까지 나누면 무엇을 재는지 흐려집니다.
    model = app.state.chat_model_override or build_chat_model(settings)
    chat_model = app.state.chat_model_override or build_chat_model(settings, for_chat=True)
    analyzer = app.state.analyzer_override or LangGraphAnalyzer(
        model, callback_factory, embedder, settings
    )
    results = PgResultStore(app.state.session_factory)
    queue = build_analysis_queue(settings, analyzer, client, results)
    app.state.queue = queue
    await queue.start()

    server_client = build_server_client(settings, app.state.server_transport_override)
    app.state.server_client = server_client
    pool = build_checkpoint_pool(settings)
    app.state.checkpoint_pool = pool
    # `wait=False`라 여기서 커넥션을 안 엽니다. 엔진과 같은 이유입니다 —
    # DB가 죽어 있어도 헬스체크와 분석 접수는 떠 있어야 합니다.
    await pool.open(wait=False)
    saver = AsyncPostgresSaver(pool)
    # 도구가 무는 것들입니다. 요청 스코프인 `ChatContext`와 달리 앱 수명 동안 삽니다.
    deps = ChatDeps(
        context_client=HttpContextClient(
            server_client, token=settings.internal_token.get_secret_value()
        ),
        embeddings=app.state.embeddings_override or embeddings,
        store=store,
        external_transport=app.state.external_transport_override,
    )
    # 승인 레지스트리는 **엔드포인트 둘이 같이 씁니다** — SSE가 기다리고 승인 API가 깨웁니다.
    approvals = InProcessApprovalRegistry(settings.approval_timeout_seconds)
    app.state.approvals = approvals
    app.state.send_chat_message = build_send_chat_message(
        settings, chat_model, server_client, saver, callback_factory, deps, approvals
    )
    # ponytail: 기동 시 DB가 죽어 있으면 테이블을 못 만들고, 살아난 뒤에도 다시 안 만듭니다.
    # 그때는 재기동이 필요합니다 — 배포 스텝으로 옮기면 같이 해결됩니다.
    try:
        await saver.setup()
    except Exception:
        logger.exception("checkpoint 테이블을 만들지 못했습니다. 채팅이 안 됩니다")

    try:
        yield
    finally:
        await queue.stop()
        await pool.close()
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
    app.state.embedder_override = None
    app.state.embeddings_override = None
    app.state.external_transport_override = None
    app.state.transport_override = None
    # 실제 heymoa-server와 LLM에 붙습니다. 테스트가 갈아끼울 자리입니다.
    # `chat_model_override`는 분석 그래프도 같이 씁니다 — 배선은 그대로 두고 LLM만 바꿉니다.
    app.state.server_transport_override = None
    app.state.chat_model_override = None
    hide_default_422(app)
    app.include_router(health.router)
    app.include_router(analyses.router)
    app.include_router(agent_chats.router)
    return app


app = create_app()
