"""실시간 lane 의 조립입니다. 분류 cycle·관계 흐름·색인 따라잡기와 그 판정자입니다."""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.proposal_index import ProposalIndexReader
from heymoa.application.interfaces.relations import (
    RelationEventRepository,
    RelationJudge,
    RelationQueueRepository,
)
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.agendas.live_settle_service import LiveAgendaSettleService
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.live_index_service import LiveIndexService
from heymoa.application.services.relations.live_relation_service import LiveRelationService
from heymoa.application.services.relations.stage import RelationStage
from heymoa.infrastructure import observability
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.agent.live.relations.jev_judge import JevRelationJudge
from heymoa.infrastructure.agent.live.relations.judge import LiveRelationJudge
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.decisions import JevDecisions
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_agendas import LiveAgendasObserver
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.observability.live_index import LiveIndexObserver
from heymoa.infrastructure.observability.live_relations import LiveRelationObserver
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.agendas.settle_queue_dao import AgendaSettleQueueDao
from heymoa.infrastructure.persistence.deleted_note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.live.live_index_dao import LiveIndexDao
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao
from heymoa.infrastructure.persistence.live.relation_claim_dao import RelationClaimDao
from heymoa.infrastructure.persistence.live.relation_queue_dao import RelationQueueDao
from heymoa.infrastructure.persistence.search import (
    ProposalIndexDao,
    TranscriptUnitDao,
)
from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.agendas import HttpNoteAgendas
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.live_agendas import LiveAgendaWorker
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.live_relations import LiveRelationWorker
from heymoa.infrastructure.workers.nudge import Nudge

__all__ = [
    "LiveNudges",
    "build_judge_client",
    "live_dispatch",
    "live_index",
]


@dataclass(frozen=True, slots=True)
class LiveNudges:
    """회의 끝의 마지막 명제가 분류 → 색인 → 관계를 폴링 간격 없이 잇게 하는 신호입니다."""

    index: Nudge = field(default_factory=Nudge)
    relations: Nudge = field(default_factory=Nudge)


def live_dispatch(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
    models: ModelRegistry,
    *,
    registry: Registry,
    judge_client: httpx.AsyncClient | None,
    tracing: observability.Callbacks,
    nudges: LiveNudges | None = None,
) -> tuple[LiveDispatchWorker, LiveRelationWorker | None]:
    """분류 cycle 과 관계 흐름입니다. 관계 흐름은 cycle 의 신호를 받아야 해서 같은 자리에서 세웁니다.

    관계 스위치가 꺼져 있으면 관계 흐름을 세우지 않습니다.
    """
    nudges = nudges or LiveNudges()
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    judge = _judge(policies, judge_client)
    progress = registry.get(LiveProgressDao)
    index = registry.get(ProposalIndexDao, revival_batches=policies.indexing.revival_batches)
    ledger = HttpRelationLedger(server, policies.relations)
    arrivals = registry.get(RelationQueueDao)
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
            registry.get(RelationClaimDao),
            notes_per_tick=lane.relation_notes_per_tick,
            backoff_seconds=lane.relation_backoff_seconds,
            backoff_max_seconds=lane.relation_backoff_max_seconds,
            retry_window_seconds=lane.relation_retry_window_seconds,
            failure_limit=lane.delivery_limit,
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
        registry.get(TranscriptUnitDao),
        index,
        # 정밀 판정 모델이 새 명제를 거르면 Jev 는 관계에만 씁니다. 같은 명제를 두 번 거르지 않습니다.
        judge=None if policies.live.precision_judge.has_model_judge() else judge,
        judgement=policies.live.judge,
        deleted_notes=registry.get(DeletedNoteDao),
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
        wake_index=nudges.index.wake,
    )
    if relations is None:
        return worker, None
    return worker, LiveRelationWorker(
        relations,
        LiveRelationObserver(),
        interval_seconds=lane.relation_poll_seconds,
        sleep=nudges.relations.sleep,
    )


def live_agendas(
    policies: Policies,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    *,
    registry: Registry,
    tracing: observability.Callbacks,
) -> LiveAgendaWorker:
    """회의 중 안건 확정입니다. 분류 cycle 밖에서 처리한 묶음 수를 보고 돕니다."""
    agendas = policies.agendas
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    settlement = LiveAgendaSettlement(
        HttpNoteAgendas(server),
        remote,
        TranscriptTexts(remote),
        LangChainAgendaSettler(agendas.live, agendas, models, prompts, tracing),
        registry.get(AgendaIndexDao),
        agendas,
    )
    service = LiveAgendaSettleService(settlement, registry.get(AgendaSettleQueueDao), agendas)
    return LiveAgendaWorker(service, LiveAgendasObserver(), interval_seconds=agendas.poll_seconds)


def live_index(
    policies: Policies,
    server: httpx.AsyncClient,
    *,
    registry: Registry,
    nudges: LiveNudges | None = None,
) -> LiveIndexWorker:
    """실시간 cycle 밖에서 색인을 따라잡는 작업입니다. 서버에는 끝난 회의에만 한 번 묻습니다."""
    nudges = nudges or LiveNudges()
    progress = registry.get(LiveIndexDao)
    index = registry.get(ProposalIndexDao, revival_batches=policies.indexing.revival_batches)
    service = LiveIndexService(
        HttpLiveClient(server, policies.live.max_context_segments),
        progress,
        index,
        lane=policies.lane,
        deleted_notes=registry.get(DeletedNoteDao),
    )
    return LiveIndexWorker(
        service,
        LiveIndexObserver(),
        interval_seconds=policies.lane.index_interval_seconds,
        sleep=nudges.index.sleep,
        wake_relations=nudges.relations.wake,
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


def _relations(
    settings: Settings,
    policies: Policies,
    ledger: RelationEventRepository,
    arrivals: RelationQueueRepository,
    index: ProposalIndexReader,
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
