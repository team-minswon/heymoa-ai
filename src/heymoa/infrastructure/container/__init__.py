"""조립 루트. **여기만 모든 구현을 압니다.**

지키는 것 둘입니다. **엮기만 하고 판단은 안 합니다** — 무엇을 고를지는 `.env`와 yml이
정합니다. **수명이 `container()` 하나입니다** — 여는 자리가 하나여야 닫는 자리도 하나고,
흩어지면 종료 때 새는 것이 생깁니다.

async인 이유는 `AsyncPostgresSaver`가 만들 때 실행 중인 루프를 요구해서입니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.policies.callback import TrustedOrigins
from heymoa.application.services.approval import ApprovalService
from heymoa.application.services.chat_message import ChatMessageService
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.live.classifier import build_live_context_classifier
from heymoa.infrastructure.agent.live.inputs.vectors import VectorCache
from heymoa.infrastructure.approvals import InMemoryApprovalGate
from heymoa.infrastructure.config.settings import ObservabilitySettings, RuntimeSettings
from heymoa.infrastructure.container.adapters import (
    build_host_of,
    build_index,
    build_live_embeddings,
    build_prompts,
    build_search,
    build_server_client,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.container.lanes import build_analysis, build_chat, live_dispatch
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import (
    ProductionPrompts,
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.checkpoints import (
    create_checkpoint_pool,
    create_checkpointer,
)
from heymoa.infrastructure.persistence.engine import create_engine
from heymoa.infrastructure.policies.loading import (
    load_prompts,
)
from heymoa.infrastructure.server.live_contract import require_pinned_server_contract
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker

__all__ = ["Container", "Settings", "container"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Container:
    """presentation이 꺼내 쓰는 것입니다. **서비스뿐입니다.**

    자원(연결 풀·클라이언트)을 안 담습니다. 담으면 라우트가 그것을 꺼내 쓰기 시작하고
    수명이 다시 흩어집니다.
    """

    settings: Settings
    analyze: TranscriptAnalysisService
    chat: ChatMessageService
    approve: ApprovalService
    context_classifier: ContextClassifier
    callback_origins: TrustedOrigins
    """어느 주소로 알려도 되는지입니다. 라우트가 접수 단계에서 이것으로 거릅니다."""


@asynccontextmanager
async def container(settings: Settings | None = None) -> AsyncGenerator[Container]:
    """자원을 열고 서비스를 엮고, 나갈 때 역순으로 닫습니다.

    FastAPI `lifespan`이 이것을 씁니다. 테스트도 같은 자리를 씁니다.
    """
    resolved = settings or Settings.from_env()
    # 로그 설정은 여기서 하지 않습니다. 이 함수는 lifespan에서 열리는데 그때는 uvicorn이
    # 이미 기동 로그를 찍었습니다. 진입점이 import 시점에 겁니다 (`presentation/app.py`).
    engine = create_engine(resolved.database.url, echo=resolved.database.echo)
    pool = create_checkpoint_pool(resolved.database.url)
    server = build_server_client(resolved.server)
    fallbacks = load_prompts()
    prompts = build_prompts(resolved.observability, fallbacks)
    audit = _start_prompt_audit(resolved.observability, fallbacks)
    worker: asyncio.Task[None] | None = None
    try:
        await pool.open(wait=True)
        checkpointer = create_checkpointer(pool)
        # checkpoint 테이블을 만듭니다. 안 부르면 첫 채팅 요청에서 죽습니다.
        await checkpointer.setup()
        logger.info("조립을 마쳤습니다: db=%s", build_host_of(resolved.database.url))
        tokenizer = TiktokenCodec()
        assembled = _assemble(resolved, engine, server, checkpointer, prompts, tokenizer)
        worker = _start_live_dispatch(
            resolved.runtime,
            lambda: live_dispatch(
                resolved, engine, server, assembled.context_classifier, tokenizer
            ),
        )
        yield assembled
    finally:
        await _stop_background(worker, audit)
        # 안 보낸 trace를 밀어냅니다. 안 부르면 마지막 몇 실행이 Langfuse에 안 뜹니다.
        observability.flush()
        await server.aclose()
        await pool.close()
        await engine.dispose()


def _start_prompt_audit(
    settings: ObservabilitySettings,
    fallbacks: Mapping[str, str],
) -> asyncio.Task[None] | None:
    """Langfuse를 켠 환경에서만, 코드와 production이 갈렸는지 주기로 봅니다.

    요청 경로가 쓰는 원본을 여기에 넘기지 않습니다. 그쪽은 캐시와 fallback으로 답해서
    Langfuse가 죽어도 "같음"으로 보입니다.

    돌려준 task를 부르는 쪽이 붙잡고 있어야 합니다. 놓으면 GC가 도중에 거둡니다.
    """
    if not settings.tracing_enabled:
        return None
    return asyncio.create_task(drift.watch(ProductionPrompts(), fallbacks))


def _start_live_dispatch(
    settings: RuntimeSettings,
    factory: Callable[[], LiveDispatchWorker],
) -> asyncio.Task[None] | None:
    """**계약을 pin하기 전에는 안 띄웁니다.** 설정 하나로 미검증 server 를 읽고 쓰는 것을
    막습니다 — 그 실패는 남의 DB 에 남아서 되돌리기가 비쌉니다."""
    if not settings.live_context_enabled:
        return None
    require_pinned_server_contract()
    return asyncio.create_task(factory().run())


async def _stop_background(*tasks: asyncio.Task[None] | None) -> None:
    for task in tasks:
        if task is None:
            continue
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as error:  # noqa: BLE001
            logger.error(
                "background task 종료를 회수했습니다: error_type=%s",
                type(error).__name__,
            )


def _assemble(
    settings: Settings,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    checkpointer: AsyncPostgresSaver,
    prompts: PromptSource,
    tokenizer: TiktokenCodec,
) -> Container:
    """엮기만 합니다. 여기에 조건 분기가 늘어나면 판단이 새어 들어온 것입니다."""
    gate = InMemoryApprovalGate()
    models = ModelRegistry(settings.llm.api_key.get_secret_value(), settings.llm.api_base)
    search = build_search(settings, engine)
    index = build_index(settings, engine)
    # 하나를 만들어 둘에 같이 넘깁니다. Langfuse 연결이 한 벌이어야 합니다.
    tracing = observability.build_callback_factory(settings.observability)
    return Container(
        settings=settings,
        analyze=build_analysis(settings, engine, server, models, prompts, index, tracing),
        chat=build_chat(
            settings, engine, server, models, prompts, search, checkpointer, tracing, gate
        ),
        approve=ApprovalService(gate),
        context_classifier=build_live_context_classifier(
            models,
            prompts,
            tokenizer=tokenizer,
            callbacks=tracing,
            vectors=VectorCache(build_live_embeddings(settings)),
        ),
        callback_origins=TrustedOrigins.of(
            settings.server.callback_origins, settings.server.internal_token.get_secret_value()
        ),
    )
