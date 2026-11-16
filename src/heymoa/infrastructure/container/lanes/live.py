"""실시간 lane 의 조립입니다. 분류 cycle·관계 흐름·색인 따라잡기와 그 판정자입니다."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from heymoa.application.interfaces.agendas import AgendaSettler
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.relations import RelationLinker
from heymoa.application.policies.meeting_analysis import MeetingCall
from heymoa.application.services.agendas.live_inputs import TranscriptTexts
from heymoa.application.services.agendas.live_settlement import LiveAgendaSettlement
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.live_index_service import LiveIndexService
from heymoa.application.services.live_link.agenda_link import AgendaLinkSteps
from heymoa.application.services.live_link.link_service import LiveLinkService
from heymoa.application.services.live_link.relation_link import RelationLinkSteps
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.languages import ByLanguageAgendaSettler, ByLanguageRelationLinker
from heymoa.infrastructure.agent.live.link.agenda_graph import build_agenda_graph
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.agent.live.link.relation_graph import build_relation_graph
from heymoa.infrastructure.agent.live.link.threads import LangGraphLinkThreads
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.decisions import JevDecisions
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver
from heymoa.infrastructure.observability.live_index import LiveIndexObserver
from heymoa.infrastructure.observability.live_link import LiveLinkObserver
from heymoa.infrastructure.observability.model_references import UnknownReferenceObserver
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.agendas.settle_queue_dao import LinkQueueDao
from heymoa.infrastructure.persistence.checkpoints.checkpoint_saver import PgCheckpointSaver
from heymoa.infrastructure.persistence.deleted_note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.live.live_index_dao import LiveIndexDao
from heymoa.infrastructure.persistence.live.live_progress_dao import LiveProgressDao
from heymoa.infrastructure.persistence.live.relation_progress_dao import RelationProgressDao
from heymoa.infrastructure.persistence.search import (
    ProposalIndexDao,
    TranscriptUnitDao,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.server.agendas import HttpNoteAgendas
from heymoa.infrastructure.server.apply_request import JsonApplyRequestWriter
from heymoa.infrastructure.server.live_client import HttpLiveClient
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.live_link import LiveLinkWorker
from heymoa.infrastructure.workers.nudge import Nudge

__all__ = [
    "LiveNudges",
    "build_judge_client",
    "live_dispatch",
    "live_index",
    "live_link",
]


@dataclass(frozen=True, slots=True)
class LiveNudges:
    """회의 끝의 마지막 명제가 분류 → 색인 → 연결을 폴링 간격 없이 잇게 하는 신호입니다."""

    index: Nudge = field(default_factory=Nudge)
    link: Nudge = field(default_factory=Nudge)


def live_dispatch(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    classifier: ContextClassifier,
    tokenizer: TiktokenCodec,
    *,
    registry: Registry,
    judge_client: httpx.AsyncClient | None,
    nudges: LiveNudges | None = None,
) -> LiveDispatchWorker:
    """분류 cycle 입니다. 관계 스위치가 켜져 있으면 적용한 끝점 변화를 연결 워커에 적어 둡니다."""
    nudges = nudges or LiveNudges()
    lane = policies.lane
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    judge = _judge(policies, judge_client)
    index = registry.get(ProposalIndexDao, revival_batches=policies.indexing.revival_batches)
    endpoints = (
        registry.get(RelationProgressDao) if settings.runtime.live_relations_enabled else None
    )
    service = LiveDispatchService(
        remote,
        remote,
        classifier,
        JsonApplyRequestWriter(),
        registry.get(LiveProgressDao),
        tokenizer,
        registry.get(TranscriptUnitDao),
        index,
        # 정밀 판정 모델이 새 명제를 거르면 Jev 는 쓰지 않습니다. 같은 명제를 두 번 거르지 않습니다.
        judge=None if policies.live.precision_judge.has_model_judge() else judge,
        judgement=policies.live.judge,
        deleted_notes=registry.get(DeletedNoteDao),
        lane=lane,
        gate=lane.gate,
        max_concurrency=lane.max_concurrency,
        context_lines=policies.live.max_context_segments,
        endpoints=endpoints,
    )
    return LiveDispatchWorker(
        service,
        LiveDispatchObserver(),
        interval_seconds=lane.poll_interval_seconds,
        wake_index=nudges.index.wake,
    )


def live_link(
    settings: Settings,
    policies: Policies,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    checkpointer: PgCheckpointSaver,
    *,
    registry: Registry,
    nudges: LiveNudges | None = None,
    languages: Mapping[Language, tuple[Policies, PromptSource]] | None = None,
) -> LiveLinkWorker:
    """회의 중 연결(안건 ∥ 관계)입니다. 분류 cycle 밖에서 처리한 묶음 수와 임베딩을 보고 돕니다.

    관계 스위치가 꺼져 있으면 회의 끝에서도 관계 thread 를 돌리지 않고 안건만 돕니다.
    """
    nudges = nudges or LiveNudges()
    agendas = policies.agendas
    remote = HttpLiveClient(server, policies.live.max_context_segments)
    texts = TranscriptTexts(remote)
    note_agendas = HttpNoteAgendas(server)
    queue = registry.get(LinkQueueDao)
    references = UnknownReferenceObserver()
    choices = languages or {policies.language: (policies, prompts)}

    def settle(
        policy: Policies, source: PromptSource, spec: MeetingCall, call_site: str
    ) -> AgendaSettler:
        return LangChainAgendaSettler(
            spec,
            policy.agendas,
            models,
            source,
            SettlePhrases.from_phrases(policy.phrases),
            call_site=call_site,
            references=references,
        )

    live_settlers = {
        language: settle(policy, source, policy.agendas.live, "live-agenda")
        for language, (policy, source) in choices.items()
    }
    closing_settlers = {
        language: settle(policy, source, policy.agendas.closing, "live-agenda-close")
        for language, (policy, source) in choices.items()
    }
    linkers: dict[Language, RelationLinker] = {
        language: LangChainRelationLinker(
            policy.agendas.relation,
            policy.agendas.empty_attempts,
            models,
            source,
            references,
            labels=policy.phrases if language is Language.EN else None,
        )
        for language, (policy, source) in choices.items()
    }
    settlement = LiveAgendaSettlement(
        note_agendas,
        remote,
        texts,
        live_settlers[policies.language]
        if languages is None
        else ByLanguageAgendaSettler(live_settlers),
        closing_settlers[policies.language]
        if languages is None
        else ByLanguageAgendaSettler(closing_settlers),
        registry.get(AgendaIndexDao),
        agendas,
    )
    # 한 언어만 조립하면 그 정책을 모든 노트 언어에 씁니다. 연결기도 그 언어 하나로 돕니다
    relations = {lang: choices.get(lang, (policies, prompts))[0].relations for lang in Language}
    relation_steps = RelationLinkSteps(
        remote,
        texts,
        registry.get(ProposalIndexDao, revival_batches=policies.indexing.revival_batches),
        note_agendas,
        linkers[policies.language] if languages is None else ByLanguageRelationLinker(linkers),
        registry.get(RelationProgressDao),
        HttpRelationLedger(server, relations),
        queue,
        agendas,
        relations,
    )
    threads = LangGraphLinkThreads(
        build_agenda_graph(AgendaLinkSteps(settlement, queue, agendas), checkpointer),
        build_relation_graph(relation_steps, checkpointer),
    )
    return LiveLinkWorker(
        LiveLinkService(
            queue, threads, agendas, relations_enabled=settings.runtime.live_relations_enabled
        ),
        LiveLinkObserver(),
        interval_seconds=agendas.poll_seconds,
        sleep=nudges.link.sleep,
    )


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
        wake_link=nudges.link.wake,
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
