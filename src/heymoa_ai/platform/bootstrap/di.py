"""구현을 정하는 곳. 실행 수단이나 저장소를 바꿀 때 고칠 파일은 여기 하나입니다.

`compose`가 조립의 전부입니다. **`create_app`은 이 함수를 인자로 받습니다** — 그래서
프로덕션 코드에 테스트용 갈아끼우기 구멍이 없고, 테스트는 자기 조립 함수를 넘깁니다.
"""

import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from langchain_openai import OpenAIEmbeddings
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa_ai.analysis.adapters.embedding import OpenAIEmbedder
from heymoa_ai.analysis.adapters.graph import LangGraphAnalyzer
from heymoa_ai.analysis.adapters.notifier import HttpNotifier
from heymoa_ai.analysis.adapters.queue import InProcessQueue
from heymoa_ai.analysis.adapters.result_store import PgResultStore
from heymoa_ai.analysis.api.deps import AnalysisServices
from heymoa_ai.analysis.application.run_analysis import RunAnalysis
from heymoa_ai.analysis.domain.ports import AnalysisResultStore, TranscriptAnalyzer
from heymoa_ai.chat.adapters.approval import InProcessApprovalRegistry
from heymoa_ai.chat.adapters.graph import LangGraphChatAgent
from heymoa_ai.chat.adapters.server.client import HttpContextClient
from heymoa_ai.chat.adapters.tools.types import ChatDeps
from heymoa_ai.chat.api.deps import ChatServices
from heymoa_ai.chat.application.send_chat_message import SendChatMessage
from heymoa_ai.chat.domain.ports import ApprovalRegistry
from heymoa_ai.platform.bootstrap.services import Services
from heymoa_ai.platform.config.settings import DatabaseSettings, ServerSettings, Settings
from heymoa_ai.platform.db.embeddings import PgEmbeddingStore
from heymoa_ai.platform.db.engine import create_engine, create_session_factory, psycopg_url
from heymoa_ai.platform.llm.graph_runtime import GraphRuntime, ToolCallingModel
from heymoa_ai.platform.llm.models import build_chat_model, build_embeddings
from heymoa_ai.platform.llm.prompts import LangfusePrompts, PromptSource, StaticPrompts
from heymoa_ai.platform.observability.tracing import build_tracing_callback_factory, flush_tracing

__all__ = [
    "Compose",
    "build_analysis_queue",
    "build_checkpoint_pool",
    "build_http_client",
    "build_prompt_source",
    "build_send_chat_message",
    "build_server_client",
    "compose",
]

logger = logging.getLogger(__name__)

Compose = Callable[[Settings], AbstractAsyncContextManager[Services]]
"""조립 함수의 모양입니다. 열면 `Services`를 주고, 닫으면 자원을 정리합니다."""


@dataclass(frozen=True, slots=True)
class _Shared:
    """두 슬라이스가 함께 쓰는 것입니다.

    묶는 이유는 배선 함수의 인자 수입니다. 펴서 넘기면 함수마다 다섯을 늘어놓게 되고,
    하나를 더할 때 서명 셋을 고치게 됩니다.

    **`GraphRuntime`은 여기 없습니다.** 추론 강도가 슬라이스마다 다르고(APP-236),
    공유하는 것은 그 재료(프롬프트 출처·trace 콜백)까지입니다.
    """

    settings: Settings
    prompts: PromptSource
    callback_factory: Callable[[], list[Any]]
    embeddings: OpenAIEmbeddings
    store: PgEmbeddingStore

    @classmethod
    def of(cls, settings: Settings, session_factory: async_sessionmaker[AsyncSession]) -> "_Shared":
        return cls(
            settings=settings,
            prompts=build_prompt_source(settings),
            callback_factory=build_tracing_callback_factory(settings.observability),
            embeddings=build_embeddings(settings.llm),
            store=PgEmbeddingStore(session_factory),
        )


@asynccontextmanager
async def compose(settings: Settings) -> AsyncGenerator[Services, None]:
    """자원을 만들고 배선한 뒤 `Services`를 냅니다. 닫을 때 만든 역순으로 정리합니다.

    **여기가 갖는 것은 자원의 수명뿐입니다.** 무엇을 무엇에 물리는지는 슬라이스별
    배선 함수가 갖습니다 — 그래야 연동 하나를 더할 때 이 함수를 안 봐도 됩니다.

    **기동이 DB에 안 묶입니다.** 엔진도 checkpoint 풀도 여기서 커넥션을 열지 않습니다.
    DB 순간 장애에 헬스체크와 분석 접수까지 같이 죽으면 안 됩니다.
    """
    engine = create_engine(settings.database)
    session_factory = create_session_factory(engine)
    shared = _Shared.of(settings, session_factory)
    client = build_http_client(settings.server)
    server_client = build_server_client(settings.server)

    queue = _analysis_queue(shared, session_factory, client)
    await queue.start()

    pool = build_checkpoint_pool(settings.database)
    # `wait=False`라 여기서 커넥션을 안 엽니다. 엔진과 같은 이유입니다.
    await pool.open(wait=False)
    saver = AsyncPostgresSaver(pool)
    await _prepare_checkpoints(saver)

    try:
        yield Services(
            analysis=AnalysisServices(server=settings.server, queue=queue),
            chat=_chat_services(shared, saver, server_client),
        )
    finally:
        # 쓰는 쪽을 먼저 닫습니다.
        await queue.stop()
        await pool.close()
        await server_client.aclose()
        await client.aclose()
        await engine.dispose()
        flush_tracing()  # 컨테이너가 내려갈 때 안 보낸 trace가 남습니다.


def _analysis_queue(
    shared: _Shared, session_factory: async_sessionmaker[AsyncSession], client: httpx.AsyncClient
) -> InProcessQueue:
    """분석은 배치라 품질이 우선입니다. **추론 강도가 채팅과 다른 것이 여기입니다** (APP-236)."""
    settings = shared.settings
    runtime = GraphRuntime(
        model=build_chat_model(settings.llm, settings.llm.reasoning_effort),
        prompts=shared.prompts,
        callback_factory=shared.callback_factory,
    )
    analyzer = LangGraphAnalyzer(runtime, OpenAIEmbedder(shared.embeddings, shared.store))
    return build_analysis_queue(
        settings.server,
        settings.runtime.analysis_workers,
        analyzer,
        client,
        PgResultStore(session_factory),
    )


def _chat_services(
    shared: _Shared, saver: BaseCheckpointSaver[Any], server_client: httpx.AsyncClient
) -> ChatServices:
    """채팅은 사람이 화면 앞에서 기다립니다. 그래서 추론 강도를 분석보다 낮게 씁니다."""
    settings = shared.settings
    approvals = InProcessApprovalRegistry(settings.runtime.approval_timeout_seconds)
    runtime = GraphRuntime(
        model=build_chat_model(settings.llm, settings.llm.chat_effort),
        prompts=shared.prompts,
        callback_factory=shared.callback_factory,
    )
    send_chat_message = build_send_chat_message(
        settings.server,
        runtime,
        server_client,
        saver,
        # 요청 스코프인 `ChatContext`와 달리 앱 수명 동안 삽니다.
        ChatDeps(
            context_client=HttpContextClient(server_client, token=settings.server.token),
            embeddings=shared.embeddings,
            store=shared.store,
        ),
        approvals,
    )
    return ChatServices(approvals=approvals, send_chat_message=send_chat_message)


async def _prepare_checkpoints(saver: AsyncPostgresSaver) -> None:
    """테이블이 없으면 만듭니다. **실패해도 기동은 계속합니다** — 분석과 헬스체크는
    checkpoint 없이도 돌아야 합니다.

    ponytail: 기동 시 DB가 죽어 있으면 살아난 뒤에도 다시 안 만듭니다. 그때는 재기동이
    필요합니다 — 배포 스텝으로 옮기면 같이 해결됩니다.
    """
    try:
        await saver.setup()
    except Exception:
        logger.exception("checkpoint 테이블을 만들지 못했습니다. 채팅이 안 됩니다")


def build_prompt_source(settings: Settings) -> PromptSource:
    """키가 곧 스위치입니다. 어느 구현을 쓸지는 여기서 한 번만 정합니다."""
    return LangfusePrompts() if settings.observability.tracing_enabled else StaticPrompts()


def build_http_client(
    settings: ServerSettings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.callback_timeout_seconds, transport=transport)


def build_analysis_queue(
    settings: ServerSettings,
    workers: int,
    analyzer: TranscriptAnalyzer,
    client: httpx.AsyncClient,
    results: AnalysisResultStore,
) -> InProcessQueue:
    notifier = HttpNotifier(client, settings.token, settings.base_url)
    use_case = RunAnalysis(analyzer=analyzer, results=results, notifier=notifier)
    return InProcessQueue(use_case, workers=workers)


def build_server_client(
    settings: ServerSettings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """heymoa-server 내부 조회 API 전용 클라이언트입니다.

    callback 클라이언트와 나누는 이유는 `base_url`입니다 — callback은 요청이 준 절대 URL로
    쏘고, 이쪽은 우리가 아는 상대 경로로 붙습니다.
    """
    return httpx.AsyncClient(
        base_url=settings.base_url,
        timeout=settings.callback_timeout_seconds,
        transport=transport,
    )


def build_send_chat_message(
    settings: ServerSettings,
    runtime: GraphRuntime[ToolCallingModel],
    server_client: httpx.AsyncClient,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    deps: ChatDeps | None = None,
    approvals: ApprovalRegistry | None = None,
) -> SendChatMessage:
    """`deps`가 없으면 도구 없이 돕니다 — APP-76까지의 구성입니다."""
    context_client = HttpContextClient(server_client, token=settings.token)
    agent = LangGraphChatAgent(runtime, context_client, checkpointer, deps, approvals)
    return SendChatMessage(agent)


def build_checkpoint_pool(settings: DatabaseSettings) -> AsyncConnectionPool[Any]:
    """LangGraph checkpointer용 커넥션 풀입니다.

    **아래 인자를 줄이지 마세요.** 풀·keepalive·`tcp_user_timeout`·`check` 넷을 겹쳐야
    프로덕션에서 채팅이 십수 분 멈추던 경우가 막힙니다. 근거와 되돌리는 조건은
    [ADR](../../../../docs/decisions/2026-07-28-checkpoint-connection-stability.md)에 있습니다.
    """
    return AsyncConnectionPool(
        psycopg_url(settings.url),
        open=False,
        # 죽은 커넥션을 사용자 요청에 물리지 않고 여기서 걸러냅니다.
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
            # ms 단위입니다. 이 값이 없으면 `check`의 `SELECT 1`도 같이 매달립니다.
            "tcp_user_timeout": 10_000,
        },
    )
