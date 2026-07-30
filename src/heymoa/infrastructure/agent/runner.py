"""`AgentRunner` 구현. 그래프를 profile마다 한 번 컴파일해 두고 턴마다 세션을 엽니다."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.interfaces.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.context import TurnContext
from heymoa.application.policies.chat import ChatPolicy, ResolvedProfile
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.branches.handoff.tool import is_handoff
from heymoa.infrastructure.agent.builder import ROLES, build_agent_graph
from heymoa.infrastructure.agent.context.retrievers import for_kind
from heymoa.infrastructure.agent.orchestrator import AgentGraph
from heymoa.infrastructure.agent.session import GraphSession
from heymoa.infrastructure.agent.stream.events import GraphEvents
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability import CHAT, Callbacks, measure
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

__all__ = ["LangGraphAgentRunner"]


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
        callbacks: Callbacks = list,
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts
        self._catalog = catalog
        self._deps = deps
        self._contexts = contexts
        self._checkpointer = checkpointer
        self._callbacks = callbacks
        self._graphs: dict[str, AgentGraph] = {}

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        """**계측의 수명이 세션입니다.** 승인이 끼면 `stream()`이 여러 번 불리는데,
        사용자가 기다린 시간은 그 조각들의 합이 아니라 세션 전체입니다.

        `finally`라 모든 종료 경로가 여기를 지나갑니다 — 클라이언트가 끊어 이
        컨텍스트가 닫히는 경우까지요. 그 경우가 오히려 "얼마나 기다리다 떠났나"라
        값이 나갑니다.
        """
        profile = self._policy.select(turn)
        graph = self._graph_for(profile)
        # 조회 창구의 수명은 `TurnContext`가 갖습니다. 여기서 만들고 닫으면 그
        # 뒷정리가 그래프 코드에 섞입니다.
        retriever = for_kind(profile.spec.context)
        # 이 턴 전용 콜백입니다. 끝난 뒤 `measure`가 여기서 trace id를 되받습니다.
        callbacks = self._callbacks()
        with measure(CHAT, turn.chat_id, callbacks) as metrics:
            async with self._contexts.session() as sources:
                context = AgentContext(
                    turn=turn,
                    credentials=credentials,
                    sources=sources,
                    metrics=metrics,
                    # 뺄 노트를 정하는 것도 리트리버입니다. 여기서 kind를 다시 보면
                    # 같은 판정이 두 곳에 생깁니다.
                    exclude_note_id=retriever.excluded_note(turn),
                )
                yield GraphSession(
                    graph,
                    context,
                    self._events(),
                    profile.limits.orchestrator_steps,
                    callbacks,
                )

    def _graph_for(self, profile: ResolvedProfile) -> AgentGraph:
        """profile 하나에 그래프 하나입니다. 기동 뒤 첫 턴에 한 번 컴파일합니다."""
        if profile.key not in self._graphs:
            self._graphs[profile.key] = build_agent_graph(
                profile,
                self._models,
                self._prompts,
                self._catalog,
                self._deps,
                self._checkpointer,
            )
        return self._graphs[profile.key]

    def _events(self) -> GraphEvents:
        return GraphEvents(self._catalog, ROLES, is_handoff)
