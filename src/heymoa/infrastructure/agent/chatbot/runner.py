"""`AgentRunner` 구현입니다. 그래프를 한 번 컴파일해 두고 턴마다 세션을 엽니다."""

import asyncio
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.chat.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.chat.context import TurnContext
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    ProjectKnowledgeRepository,
)
from heymoa.application.interfaces.search.proposal_search import ProposalReader
from heymoa.application.interfaces.search.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.interfaces.write_intents import WriteIntents
from heymoa.application.policies.chat import ChatPolicy, ResolvedProfile
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.branches.handoff.tool import is_handoff
from heymoa.infrastructure.agent.chatbot.builder import (
    ANSWER_NODES,
    NARRATION_NODES,
    build_agent_graph,
)
from heymoa.infrastructure.agent.chatbot.explorers import REPORT_TOOL
from heymoa.infrastructure.agent.chatbot.orchestrator import AgentGraph
from heymoa.infrastructure.agent.chatbot.session import GraphSession, to_approval_request
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.agent.chatbot.stream.progress_lines import ProgressMoments
from heymoa.infrastructure.external.http import Transport
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability import CHAT, measure
from heymoa.infrastructure.observability.knowledge.graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
from heymoa.infrastructure.observability.knowledge.project_knowledge import (
    KnowledgeReadObserver,
    MeasuredProjectKnowledge,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.policies.translations import translated
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.tools.explorers import SUFFIX
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["LangGraphAgentRunner", "build_chat_runner"]

_KIND_PREFIX = "code/chat/kind/"


class LangGraphAgentRunner(AgentRunner):
    def __init__(
        self,
        policy: ChatPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        catalog: ToolCatalog,
        deps: ToolDeps,
        contexts: TurnContext,
        checkpointer: BaseCheckpointSaver[str],
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._catalog = catalog
        self._deps = deps
        self._contexts = contexts
        self._checkpointer = checkpointer
        self._compiled: AgentGraph | None = None

    def prepare(self) -> None:
        """공통 그래프를 기동 때 컴파일합니다."""
        key = next(iter(self._policy.profiles))
        self._graph(
            ResolvedProfile(
                key=key,
                spec=self._policy.profiles[key],
                providers=self._policy.providers,
                limits=self._policy.limits,
                sources=self._policy.sources,
                explorers=self._policy.explorers,
                delegation=self._policy.delegation,
                repair=self._policy.repair,
                plan=self._policy.plan,
            )
        )

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentialsDto
    ) -> AsyncGenerator[AgentSession]:
        """턴 하나의 세션을 열고 닫습니다. 그 사이를 계측합니다."""
        profile = self._policy.select_profile(turn)
        graph = self._graph(profile)
        key = turn.turn_id or turn.chat_id
        with measure(CHAT, key) as metrics:
            reads = asyncio.Semaphore(profile.limits.max_concurrent_reads)
            async with self._contexts.session(reads) as sources:
                context = AgentContext(
                    turn=turn,
                    credentials=credentials,
                    sources=sources,
                    metrics=metrics,
                    reads=reads,
                )
                yield GraphSession(
                    graph,
                    context,
                    self._build_events(profile, context),
                    profile.limits.orchestrator_steps,
                    phrases=self._deps.phrases,
                )

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        """굳어 있는 지점에 남은 interrupt 의 승인 id 를 돌려줍니다. 세션은 열지 않습니다.

        Returns:
            남은 interrupt 가 없으면 None 입니다.
        """
        graph = self._graph(self._policy.select_profile(turn))
        snapshot = await graph.aget_state({"configurable": {"thread_id": turn.chat_id}})
        if not snapshot.interrupts:
            return None
        return to_approval_request(snapshot.interrupts[0].value).approval_id

    def _graph(self, profile: ResolvedProfile) -> AgentGraph:
        """처음 부를 때 그래프를 한 번 컴파일해 두고 돌려줍니다."""
        if self._compiled is None:
            self._compiled = build_agent_graph(
                profile,
                self._policy.select_profile,
                self._models,
                self._prompts,
                self._catalog,
                self._deps,
                self._checkpointer,
            )
        return self._compiled

    def _build_events(self, profile: ResolvedProfile, context: AgentContext) -> GraphEvents:
        """스트림 번역기를 만듭니다. 고쳐 쓰기를 켜면 답을 노드가 끝날 때 흘립니다."""
        held = profile.repair.enabled
        rendering = self._policy.limits.rendering
        return GraphEvents(
            self._catalog,
            lambda name: _hides_card(name) or not self._catalog.shows_step(name),
            context.references,
            answers=frozenset() if held else ANSWER_NODES,
            hold_chars=rendering.plan_hold_chars,
            narrates=NARRATION_NODES,
            holds=ANSWER_NODES if held else frozenset(),
            report_leak=context.metrics.count_narration_leak,
            hands_back=lambda name: name == REPORT_TOOL,
            delegates=lambda name: self._catalog.contract_name(name).endswith(SUFFIX),
            progress=ProgressMoments(self._policy.progress),
            report_wording=context.metrics.count_wording,
            kinds=_reference_kinds(self._deps.phrases),
        )


def _reference_kinds(phrases: Mapping[str, str]) -> dict[str, str] | None:
    """참조 번호 접두사(N·P·K·R·E·D)의 화면 이름을 돌려줍니다.

    Returns:
        번역이 없으면 None 입니다.
    """
    names = translated(phrases, _KIND_PREFIX)
    return None if names is None else {kind: names[f"{_KIND_PREFIX}{kind}"] for kind in "NPKRED"}


def _hides_card(name: str) -> bool:
    """단계 줄로 서지 않는 호출인지 봅니다."""
    return is_handoff(name) or name == REPORT_TOOL


def build_chat_runner(
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    *,
    server: httpx.AsyncClient,
    search: TranscriptReader,
    proposals: ProposalReader | None,
    provider: httpx.AsyncBaseTransport | None,
    external_writes: bool,
    checkpointer: BaseCheckpointSaver[str],
    knowledge_index: ProjectKnowledgeRepository | None = None,
    web: WebSearch | None = None,
    agendas: AgendaReader | None = None,
    intents: WriteIntents | None = None,
) -> LangGraphAgentRunner:
    """채팅 runner 를 엮습니다.

    Args:
        server: heymoa-server 로 나가는 클라이언트입니다.
        search: 전사 검색입니다.
        proposals: 명제 검색입니다. 비우면 `proposals_search` 가 쓸 수 없다고 답합니다.
        provider: Linear·GitHub 호출의 transport 입니다. 비우면 실제 provider 로 나갑니다.
        external_writes: 쓰기 도구가 provider 에 실제로 써도 되는지입니다.
        knowledge_index: 승인 항목 색인입니다. 비우면 승인 지식 한 걸음이 이웃을 관계 순서로 싣습니다.
        web: 웹 검색입니다. 비우면 `web_search` 가 쓸 수 없다고 답합니다.
        agendas: 회의 안건 검색입니다. 비우면 `agendas_search` 가 쓸 수 없다고 답합니다.
        intents: 바깥 쓰기를 승인 하나에 한 번만 보내도록 표시합니다. 비우면 표시하지 않습니다.
    """
    return LangGraphAgentRunner(
        policies.chat,
        models,
        prompts,
        default_catalog(policies.chat.limits.rendering, phrases=policies.phrases),
        ToolDeps(
            search=search,
            external=Transport(policies.tools.http_timeout_seconds, provider),
            knowledge=MeasuredProjectKnowledge(
                HttpProjectKnowledge(server, policies.server_reads), KnowledgeReadObserver()
            ),
            graph=MeasuredGraphTraverser(
                GraphRetriever(
                    HttpKnowledgeGraph(server, policies.server_reads),
                    policies.knowledge_graph,
                ),
                TraversalObserver(),
            ),
            external_writes=external_writes,
            proposals=proposals,
            agendas=agendas,
            knowledge_index=knowledge_index,
            heymoa=AgentApi(server, policies.server_reads),
            web=web,
            web_policy=policies.chat.web_search,
            phrases=policies.phrases,
            intents=intents,
        ),
        TurnScopedContexts(HttpContextSource(server, policies.server_reads)),
        checkpointer,
    )
