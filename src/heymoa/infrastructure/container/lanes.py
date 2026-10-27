"""채팅과 노트·프로젝트·채팅 삭제의 조립입니다."""

from collections.abc import Mapping

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.agent import AgentRunner
from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.meeting_review_approval import MeetingReviewApprovedHandler
from heymoa.application.services.note_deletion import DeletedNoteSweepService, NoteDeletedHandler
from heymoa.application.services.scope_deletion import ChatDeletedHandler, ProjectDeletedHandler
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.agent.languages import ByLanguageAgentRunner
from heymoa.infrastructure.container.adapters import build_sqs_client
from heymoa.infrastructure.container.analysis_lanes import (
    build_knowledge_index,
    build_knowledge_sync,
    build_meeting_record_sync,
)
from heymoa.infrastructure.container.config import Settings
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.llm.prompts import (
    PromptSource,
)
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.deleted_note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.deleted_scope_dao import DeletedScopeDao
from heymoa.infrastructure.persistence.turn_lock import ValkeyTurnLock
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.workers.deleted_note_sweep import (
    SWEEP_INTERVAL_SECONDS,
    DeletedNoteSweepWorker,
)
from heymoa.infrastructure.workers.queue_consumer import SqsConsumer

__all__ = [
    "build_chat",
    "deleted_note_sweep",
    "queue_consumer",
]


def queue_consumer(
    settings: Settings, policies: Policies, registry: Registry, server: httpx.AsyncClient
) -> SqsConsumer:
    deleted = registry.get(DeletedNoteDao)
    scopes = registry.get(DeletedScopeDao)
    approvals = MeetingReviewApprovedHandler(
        build_knowledge_sync(settings, policies, build_knowledge_index(policies, registry), server),
        build_meeting_record_sync(settings, policies, registry, server),
    )
    return SqsConsumer(
        build_sqs_client(),
        settings.runtime.queue_name,
        {
            "NOTE_DELETED": NoteDeletedHandler(deleted),
            "PROJECT_DELETED": ProjectDeletedHandler(scopes),
            "CHAT_DELETED": ChatDeletedHandler(scopes),
            "MEETING_REVIEW_APPROVED": approvals,
        },
        observer=QueueConsumerObserver(),
    )


def deleted_note_sweep(registry: Registry) -> DeletedNoteSweepWorker:
    service = DeletedNoteSweepService(registry.get(DeletedNoteDao))
    return DeletedNoteSweepWorker(service, interval_seconds=SWEEP_INTERVAL_SECONDS)


def build_chat(
    settings: Settings,
    policies: Policies,
    stream: valkey.Redis,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    prompts: PromptSource,
    searches: tuple[TranscriptReader, ProposalReader, ProjectKnowledgeRepository],
    checkpointer: BaseCheckpointSaver[str],
    turn_fence: PgTurnFence,
    web: WebSearch | None = None,
    agendas: AgendaReader | None = None,
    *,
    languages: Mapping[Language, tuple[Policies, PromptSource]] | None = None,
    webs: Mapping[Language, WebSearch] | None = None,
) -> ChatMessageService:
    """`searches` 는 채팅 도구가 찾는 세 색인(전사, 명제, 승인 항목)입니다."""
    search, proposals, knowledge_index = searches

    def build(policy: Policies, source: PromptSource) -> AgentRunner:
        runner = build_chat_runner(
            policy,
            models,
            source,
            server=server,
            token=settings.server.internal_token.get_secret_value(),
            search=search,
            proposals=proposals,
            provider=None,
            external_writes=settings.runtime.external_writes_enabled,
            checkpointer=checkpointer,
            knowledge_index=knowledge_index,
            web=(webs or {}).get(policy.language, web),
            agendas=agendas,
        )
        runner.prepare()
        return runner

    runner = (
        build(policies, prompts)
        if languages is None
        else ByLanguageAgentRunner(
            {language: build(policy, source) for language, (policy, source) in languages.items()}
        )
    )
    return ChatMessageService(
        runner,
        ValkeyTurnLock(stream, policies.turn_lock, turn_fence.claim),
    )
