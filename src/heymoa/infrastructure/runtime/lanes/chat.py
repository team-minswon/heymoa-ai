"""채팅 lane 입니다. 채팅 서비스, 턴 실행기, 제목 짓기를 만듭니다."""

from collections.abc import Mapping

import httpx
import redis.asyncio as valkey
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.chat.agent import AgentRunner
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    ProjectKnowledgeRepository,
)
from heymoa.application.interfaces.search.proposal_search import ProposalReader
from heymoa.application.interfaces.search.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.services.chat.chat_message_service import ChatMessageService
from heymoa.application.services.chat.title import ChatTitleService
from heymoa.application.services.chat.turn_relay import Wire
from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.chatbot.runner import build_chat_runner
from heymoa.infrastructure.agent.languages import ByLanguageAgentRunner
from heymoa.infrastructure.llm.chat_title import GatewayChatTitles
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability.chat_turns import ChatTurnObserver
from heymoa.infrastructure.persistence.checkpoints.turn_fence import PgTurnFence
from heymoa.infrastructure.persistence.valkey.turn_heartbeat import ValkeyTurnHeartbeat
from heymoa.infrastructure.persistence.valkey.turn_lock import ValkeyTurnLock
from heymoa.infrastructure.persistence.valkey.turn_stream import ValkeyTurnStream
from heymoa.infrastructure.persistence.valkey.write_intents import ValkeyWriteIntents
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.lanes import Lane, LaneParts
from heymoa.infrastructure.runtime.workers import WorkerSupervisor

__all__ = ["ChatLane", "build_chat", "failure_messages"]

_FAILURE_PREFIX = "code/chat/failure/"


class ChatLane(Lane):
    """채팅 lane 입니다. 웹이 쓰는 `service` · `turns` · `titles` 는 `build()` 뒤에 읽습니다."""

    name = "chat"

    service: ChatMessageService
    turns: TurnRunService
    titles: ChatTitleService

    def __init__(self, turn_entry: Wire) -> None:
        """채팅 lane 을 준비합니다.

        Args:
            turn_entry: 웹 표면의 턴 변환기입니다. 진입점이 넘깁니다.
        """
        self._turn_entry = turn_entry

    def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
        settings, policy, opened, shared = parts.settings, parts.policy, parts.opened, parts.shared
        self.service = build_chat(
            settings,
            policy,
            opened.stream,
            opened.server,
            shared.models,
            (shared.search, shared.proposals, shared.knowledge_index),
            shared.checkpointer,
            opened.registry.get(PgTurnFence),
            agendas=shared.agendas,
            languages=shared.languages,
            webs=shared.webs,
        )
        self.titles = ChatTitleService(
            GatewayChatTitles(
                opened.web_http,
                policy.chat.title,
                prompts=shared.prompts,
                providers=policy.gateway.allowed_providers,
            )
        )
        admission, drain = policy.chat_admission, policy.chat_drain
        self.turns = TurnRunService(
            ValkeyTurnStream(
                opened.stream,
                ttl_seconds=settings.stream.ttl_seconds,
                maxlen=settings.stream.maxlen,
            ),
            self._turn_entry,
            turn_timeout_seconds=policy.turn_lock.turn_timeout_seconds,
            sweep_seconds=settings.stream.cancel_sweep_seconds,
            capacity=admission.max_running_turns,
            admission_wait=admission.wait_seconds,
            retry_after=admission.retry_after_seconds,
            drain_seconds=drain.seconds,
            drain_settle_seconds=drain.settle_seconds,
            observer=ChatTurnObserver(),
            heartbeat=ValkeyTurnHeartbeat(opened.stream, policy.turn_lock.heartbeat),
            failure_messages=failure_messages(shared.languages),
        )
        workers.add_draining(self.turns, "chat-turns")


def failure_messages(
    languages: Mapping[Language, tuple[Policies, PromptSource]],
) -> dict[Language, dict[str, str]]:
    """언어마다 턴 실패 문구를 고릅니다. 번역이 없는 언어는 코드의 기본 문구를 씁니다."""
    return {
        language: {
            key.removeprefix(_FAILURE_PREFIX): text
            for key, text in policies.phrases.items()
            if key.startswith(_FAILURE_PREFIX)
        }
        for language, (policies, _) in languages.items()
    }


def build_chat(
    settings: Settings,
    policies: Policies,
    stream: valkey.Redis,
    server: httpx.AsyncClient,
    models: ModelRegistry,
    searches: tuple[TranscriptReader, ProposalReader, ProjectKnowledgeRepository],
    checkpointer: BaseCheckpointSaver[str],
    turn_fence: PgTurnFence,
    *,
    languages: Mapping[Language, tuple[Policies, PromptSource]],
    webs: Mapping[Language, WebSearch] | None = None,
    agendas: AgendaReader | None = None,
) -> ChatMessageService:
    """채팅 서비스를 만듭니다. 그래프는 언어마다 한 번 만듭니다.

    Args:
        searches: 채팅 도구가 찾는 세 색인(전사, 명제, 승인 항목)입니다.
    """
    search, proposals, knowledge_index = searches

    def build(policy: Policies, source: PromptSource) -> AgentRunner:
        runner = build_chat_runner(
            policy,
            models,
            source,
            server=server,
            search=search,
            proposals=proposals,
            provider=None,
            external_writes=settings.chat.external_writes_enabled,
            checkpointer=checkpointer,
            knowledge_index=knowledge_index,
            web=(webs or {}).get(policy.language),
            agendas=agendas,
            intents=ValkeyWriteIntents(stream, policy.tools.write_intent_ttl_seconds),
        )
        runner.prepare()
        return runner

    runner = ByLanguageAgentRunner(
        {language: build(policy, source) for language, (policy, source) in languages.items()}
    )
    return ChatMessageService(runner, ValkeyTurnLock(stream, policies.turn_lock, turn_fence.claim))
