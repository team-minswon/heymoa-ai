"""`AgentRunner` 구현. 그래프를 한 번 컴파일해 두고 턴마다 세션을 엽니다."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.interfaces.agendas import AgendaReader
from heymoa.application.interfaces.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.context import TurnContext
from heymoa.application.interfaces.project_knowledge_index import ProjectKnowledgeRepository
from heymoa.application.interfaces.proposal_search import ProposalReader
from heymoa.application.interfaces.transcript_search import TranscriptReader
from heymoa.application.interfaces.web_search import WebSearch
from heymoa.application.policies.chat import ChatPolicy, ResolvedProfile
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.application.services.chat.turn_context import TurnScopedContexts
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.language import Language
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
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability import CHAT, measure
from heymoa.infrastructure.observability.knowledge_graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
from heymoa.infrastructure.observability.project_knowledge import (
    KnowledgeReadObserver,
    MeasuredProjectKnowledge,
)
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from heymoa.infrastructure.tools.explorers import SUFFIX

__all__ = ["LangGraphAgentRunner", "build_chat_runner"]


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
        *,
        language: Language = Language.KO,
    ) -> None:
        self._language = language
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._catalog = catalog
        self._deps = deps
        self._contexts = contexts
        self._checkpointer = checkpointer
        self._compiled: AgentGraph | None = None

    def prepare(self) -> None:
        """공통 그래프를 기동 때 컴파일합니다. 턴별 지시와 범위는 요청에서 고릅니다."""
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
        """세션이 열리고 닫히는 사이가 계측 구간이고, 승인으로 스트림이 끝나면 그 조각도
        거기서 한 줄을 냅니다.

        조각들을 잇는 것은 `run_key`(턴 id)입니다. 같은 턴의 1차와 재개가 같은 열쇠를 답니다.

        server 가 중지해 이 컨텍스트가 닫히는 경우도 여기를 지나갑니다.

        조각을 건너는 것(근거·승인 대기 시각)은 여기 없습니다 — 두 대에서는 프로세스가
        다를 수 있어 checkpoint(그래프 state 와 interrupt payload)가 갖습니다.
        """
        profile = self._policy.select_profile(turn)
        graph = self._graph(profile)
        # 조회 창구의 수명은 `TurnContext`가 갖습니다. 여기서 만들고 닫으면 그
        # 뒷정리가 그래프 코드에 섞입니다.
        # 열쇠는 턴입니다 — 대화로 재면 한 대화의 실행 수십 개가 한 값으로 뭉칩니다.
        # server 없이 부르는 eval 경로는 turn_id가 비어서 대화로 떨어집니다.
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
                    phrases=self._deps.phrases if self._language is Language.EN else None,
                )

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        """굳어 있는 지점에 interrupt가 남아 있으면 그 승인 id입니다.

        세션을 안 엽니다 — 계측도 조회 창구도 필요 없고, 여는 순간 답하지 않은 실행 하나가
        지표에 남습니다.
        """
        graph = self._graph(self._policy.select_profile(turn))
        snapshot = await graph.aget_state({"configurable": {"thread_id": turn.chat_id}})
        if not snapshot.interrupts:
            return None
        return to_approval_request(snapshot.interrupts[0].value).approval_id

    def _graph(self, profile: ResolvedProfile) -> AgentGraph:
        """그래프는 언어마다 하나입니다. 기동 또는 첫 턴에 한 번 컴파일합니다.

        profile 마다 그래프를 두면 승인 카드와 재개 사이에 profile 이 바뀔 때 대기 중인 interrupt 가
        다른 그래프의 노드에 남습니다. 도구와 갈래가 profile 과 상관없이 같아 하나로 둡니다.
        """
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
        """고쳐 쓰기를 켜면 답을 노드가 끝낼 때 흘립니다. 토큰은 덧붙이기만 되는 계약이라 흘린 답은 못 바꿉니다."""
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
            kinds={prefix: self._deps.phrases[f"code/chat/kind/{prefix}"] for prefix in "NPKRED"}
            if self._language is Language.EN
            else None,
        )


def _hides_card(name: str) -> bool:
    """단계 줄로 서지 않는 호출입니다. 핸드오프는 그 안의 호출이, 보고는 위임이 끝날 때의 결론 줄이 대신 말합니다."""
    return is_handoff(name) or name == REPORT_TOOL


def build_chat_runner(
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    *,
    server: httpx.AsyncClient,
    token: str,
    search: TranscriptReader,
    proposals: ProposalReader | None,
    provider: httpx.AsyncBaseTransport | None,
    external_writes: bool,
    checkpointer: BaseCheckpointSaver[str],
    knowledge_index: ProjectKnowledgeRepository | None = None,
    web: WebSearch | None = None,
    agendas: AgendaReader | None = None,
) -> LangGraphAgentRunner:
    """채팅 runner 를 엮습니다. 운영 조립과 벤치마크가 같은 배선을 쓰도록 이 함수 하나로 만듭니다.

    프롬프트 원천은 고르지 않고 받습니다. 원천을 고르는 조립(`container`)을 벤치마크가 거치지
    않게 하려고 여기 둡니다.

    Args:
        server: heymoa-server 로 나가는 클라이언트입니다. 벤치마크는 대역 transport 를 문 것을 넘깁니다.
        token: 서버 내부 호출 토큰입니다.
        search: 전사 검색입니다. 벤치마크는 케이스가 준 hit 를 돌려주는 대역을 넘깁니다.
        proposals: 명제 검색입니다. 비우면 `proposals_search` 가 쓸 수 없다고 답합니다.
        provider: Linear·GitHub 호출의 transport 입니다. 비우면 실제 provider 로 나갑니다.
        external_writes: 쓰기 도구가 provider 에 실제로 써도 되는지입니다.
        knowledge_index: 승인 항목 색인입니다. 비우면 승인 지식 한 걸음이 이웃을 관계 순서로 싣습니다.
        web: 웹 검색입니다. 비우면 `web_search` 가 쓸 수 없다고 답합니다.
        agendas: 회의 안건 검색입니다. 비우면 `agendas_search` 가 쓸 수 없다고 답합니다.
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
                HttpProjectKnowledge(server, token, policies.server_reads), KnowledgeReadObserver()
            ),
            graph=MeasuredGraphTraverser(
                GraphRetriever(
                    HttpKnowledgeGraph(server, token, policies.server_reads),
                    policies.knowledge_graph,
                ),
                TraversalObserver(),
            ),
            external_writes=external_writes,
            proposals=proposals,
            agendas=agendas,
            knowledge_index=knowledge_index,
            heymoa=AgentApi(server, token, policies.server_reads),
            web=web,
            web_policy=policies.chat.web_search,
            phrases=policies.phrases,
        ),
        TurnScopedContexts(HttpContextSource(server, token, policies.server_reads)),
        checkpointer,
        language=policies.language,
    )
