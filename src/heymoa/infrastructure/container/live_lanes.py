"""실시간 lane 의 조립입니다. 분류 cycle·관계 흐름·색인 따라잡기와 그 판정자입니다."""

from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.proposal_index import ShortlistIndex
from heymoa.application.interfaces.relations import (
    RelationArrivals,
    RelationJudge,
    RelationLedger,
)
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.indexing import LiveIndexService
from heymoa.application.services.relations.flow import LiveRelationService
from heymoa.application.services.relations.stage import RelationStage
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.llm.decisions import JevDecisions
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.observability.live_index import LiveIndexObserver
from heymoa.infrastructure.observability.live_relations import LiveRelationObserver
from heymoa.infrastructure.persistence.database.gateway import Database
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.live.arrivals import PgRelationArrivals
from heymoa.infrastructure.persistence.live.index_progress import PgLiveIndexProgress
from heymoa.infrastructure.persistence.live.progress import PgLiveProgressRepository
from heymoa.infrastructure.persistence.live.relation_leases import PgRelationLeases
from heymoa.infrastructure.persistence.live.relation_ledger import PgRelationLedger
from heymoa.infrastructure.persistence.search import (
    Embeddings,
    PgProposalIndex,
    PgTranscriptUnits,
)
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.live_relations import LiveRelationWorker

__all__ = [
    "build_judge_client",
    "live_dispatch",
    "live_index",
    "relation_ledger",
]


def live_dispatch(
    settings: Settings,
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
    models: ModelRegistry,
    *,
    database: Database,
    embeddings: Embeddings,
    judge_client: httpx.AsyncClient | None,
    tracing: observability.Callbacks,
) -> tuple[LiveDispatchWorker, LiveRelationWorker | None]:
    """분류 cycle 과 관계 흐름입니다. 관계 흐름은 cycle 의 신호를 받아야 해서 같은 자리에서 세웁니다.

    관계 스위치가 꺼져 있으면 관계 흐름을 세우지 않습니다.
    """
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    session_factory = create_session_factory(engine)
    judge = _judge(policies, judge_client)
    progress = PgLiveProgressRepository(database)
    index = PgProposalIndex(
        session_factory,
        embeddings,
        policies.indexing.revival_batches,
    )
    ledger = relation_ledger(settings.runtime, server, database)
    arrivals = PgRelationArrivals(database)
    stage = _relations(settings, policies, ledger, arrivals, index, models, judge)
    relations = (
        None
        if stage is None
        else LiveRelationService(
            LangGraphRelationFlow(
                stage,
                judge_seconds=lane.relation_timeout_seconds,
                ledger_seconds=lane.relation_ledger_seconds,
                max_concurrency=lane.relation_max_concurrency,
                callbacks=tracing,
            ),
            remote,
            arrivals,
            PgRelationLeases(database),
            notes_per_tick=lane.relation_notes_per_tick,
            retry_limit=lane.delivery_limit,
            lease_seconds=lane.relation_lease_seconds,
        )
    )
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        JsonApplyRequestWriter(),
        progress,
        tokenizer,
        PgTranscriptUnits(session_factory),
        index,
        # 정밀 판정 모델이 새 명제를 거르면 Jev 는 관계에만 씁니다. 같은 명제를 두 번 거르지 않습니다.
        judge=None if policies.live.precision_judge.has_model_judge() else judge,
        judgement=policies.live.judge,
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        gate=lane.gate,
        max_concurrency=lane.max_concurrency,
        context_lines=policies.live.max_context_segments,
        relations=relations,
    )
    worker = LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
    )
    if relations is None:
        return worker, None
    return worker, LiveRelationWorker(
        relations, LiveRelationObserver(), interval_seconds=lane.relation_poll_seconds
    )


def live_index(
    policies: Policies,
    engine: AsyncEngine,
    server: httpx.AsyncClient,
    *,
    database: Database,
    embeddings: Embeddings,
) -> LiveIndexWorker:
    """실시간 cycle 밖에서 색인을 따라잡는 작업입니다. 서버에는 끝난 회의에만 한 번 묻습니다."""
    session_factory = create_session_factory(engine)
    progress = PgLiveIndexProgress(database)
    index = PgProposalIndex(
        session_factory,
        embeddings,
        policies.indexing.revival_batches,
    )
    service = LiveIndexService(
        HttpLiveClient(server, policies.live.max_context_segments),
        progress,
        index,
        lane=policies.lane,
        deleted_notes=PgDeletedNotes(session_factory),
    )
    return LiveIndexWorker(
        service, LiveIndexObserver(), interval_seconds=policies.lane.index_interval_seconds
    )


def build_judge_client(settings: Settings, policies: Policies) -> httpx.AsyncClient | None:
    """명제 판정 요청 한 벌입니다. 회의 본문이 판정 제공자로 나가므로 스위치가 꺼져 있으면 만들지 않습니다.

    실시간 cycle 과 색인 작업이 나눠 쓰고, 닫는 것은 만든 `container()` 입니다.
    """
    if not policies.lane.judge_enabled:
        return None
    origin = urlsplit(settings.llm.base_url)
    return httpx.AsyncClient(
        base_url=f"{origin.scheme}://{origin.netloc}",
        headers={"Authorization": f"Bearer {settings.llm.api_key.get_secret_value()}"},
    )


def _judge(policies: Policies, client: httpx.AsyncClient | None) -> PropositionJudge | None:
    if client is None:
        return None
    return JevDecisions(
        client,
        model=policies.live.judge.model,
        timeout_seconds=policies.lane.judge_timeout_seconds,
    )


def relation_ledger(
    runtime: RuntimeSettings,
    server: httpx.AsyncClient,
    database: Database,
) -> RelationLedger:
    """`server` 는 heymoa-server 가 실시간 관계를 보여 줘야 할 때 고릅니다."""
    if runtime.relation_ledger == "server":
        return HttpRelationLedger(server)
    return PgRelationLedger(database)


def _relations(
    settings: Settings,
    policies: Policies,
    ledger: RelationLedger,
    arrivals: RelationArrivals,
    index: ShortlistIndex,
    models: ModelRegistry,
    judge: PropositionJudge | None,
) -> RelationStage | None:
    """관계 흐름의 규칙입니다. 스위치가 꺼져 있으면 실시간 lane 은 관계를 만들지 않습니다.

    판정자가 `jev` 이고 판정자가 조립돼 있으면 Jev 로, 아니면 LLM 으로 판정합니다.
    """
    if not settings.runtime.live_relations_enabled:
        return None
    relation_judge: RelationJudge
    if policies.relations.judge == "jev" and judge is not None:
        relation_judge = JevRelationJudge(judge, threshold=policies.relations.judge_threshold)
    else:
        spec = policies.live.context
        relation_judge = LiveRelationJudge(
            models.chat_model(spec, max_retries=0, output_token_limit=spec.output_token_limit),
            configured_model_version(spec),
            policies.relations,
        )
    return RelationStage(
        ledger,
        arrivals,
        relation_judge,
        policies.relations,
        index,
        policies.live.retrieval,
    )
