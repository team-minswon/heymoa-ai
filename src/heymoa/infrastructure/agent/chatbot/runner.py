"""`AgentRunner` 구현. 그래프를 profile마다 한 번 컴파일해 두고 턴마다 세션을 엽니다."""

import time
from collections import OrderedDict
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.interfaces.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.context import TurnContext
from heymoa.application.policies.chat import ChatPolicy, ResolvedProfile
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.branches.handoff.tool import is_handoff
from heymoa.infrastructure.agent.chatbot.builder import ROLES, build_agent_graph
from heymoa.infrastructure.agent.chatbot.orchestrator import AgentGraph
from heymoa.infrastructure.agent.chatbot.session import GraphSession, approval_of
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability import CHAT, Callbacks, measure
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps

__all__ = ["LangGraphAgentRunner"]

TURNS_KEPT = 256
"""근거를 들고 있을 턴 수입니다.

승인 대기에는 상한이 없어서(APP-487) 이 목록이 언제 비는지를 턴의 끝으로 정할 수가
없습니다 -- 1차가 끝난 뒤 사람이 답을 안 하면 그 턴은 영영 안 끝납니다. 그래서 수명
대신 개수로 자릅니다.
"""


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
        self._turn_refs: OrderedDict[str, dict[str, str]] = OrderedDict()
        self._awaiting_since: OrderedDict[str, float] = OrderedDict()

    @asynccontextmanager
    async def session(
        self, turn: ChatTurn, credentials: ToolCredentials
    ) -> AsyncGenerator[AgentSession]:
        """**한 스트림이 한 trace입니다.** 세션이 열리고 닫히는 사이가 계측 구간이고,
        승인으로 스트림이 끝나면 그 조각도 거기서 한 줄을 냅니다.

        조각들을 잇는 것은 `run_key`(턴 id)입니다. 같은 턴의 1차와 재개가 같은 열쇠를
        달고, `langfuse_session_id`가 그 턴들을 다시 한 대화로 묶습니다.

        클라이언트가 끊어 이 컨텍스트가 닫히는 경우도 여기를 지나갑니다. 얼마나
        기다리다 떠났나가 그때 남습니다.
        """
        profile = self._policy.select(turn)
        graph = self._graph_for(profile)
        # 조회 창구의 수명은 `TurnContext`가 갖습니다. 여기서 만들고 닫으면 그
        # 뒷정리가 그래프 코드에 섞입니다.
        # 이 턴 전용 콜백입니다. `measure`가 끝날 때 여기서 trace id를 받아 갑니다.
        callbacks = self._callbacks()
        # 열쇠는 턴입니다 — 대화로 재면 한 대화의 실행 수십 개가 한 값으로 뭉칩니다.
        # server 없이 부르는 eval 경로는 turn_id가 비어서 대화로 떨어집니다.
        key = turn.turn_id or turn.chat_id
        with measure(CHAT, key, callbacks, session=turn.chat_id) as metrics:
            # ★ **사람이 기다린 시간이 조각 사이에 있습니다.** 승인이 스트림을 가르면서
            # 계측도 갈렸고, 조각마다 새로 재면 1차는 물어보자마자 닫혀 0 이고 재개는
            # 물어본 적이 없어 0 입니다 -- **5분을 기다려도 둘 다 0 을 냅니다.**
            since = self._awaiting_since.pop(key, None)
            if since is not None:
                metrics.approval_wait += time.perf_counter() - since
            async with self._contexts.session() as sources:
                context = AgentContext(
                    turn=turn,
                    credentials=credentials,
                    sources=sources,
                    metrics=metrics,
                    read_notes=self._refs_of(turn),
                )
                yield GraphSession(
                    graph,
                    context,
                    self._events(),
                    profile.limits.orchestrator_steps,
                    callbacks,
                )
        # 계측이 닫힌 뒤라야 「기다리는 채로 닫혔나」가 정해집니다.
        if metrics.closed_awaiting:
            self._awaiting_since[key] = time.perf_counter()
            while len(self._awaiting_since) > TURNS_KEPT:
                self._awaiting_since.popitem(last=False)

    def _refs_of(self, turn: ChatTurn) -> dict[str, str]:
        """★ **한 턴의 근거는 스트림 둘에 걸쳐 있습니다.**

        승인이 스트림을 가르면서(APP-487) 세션이 턴마다 하나가 아니라 조각마다 하나가
        됐습니다. 근거를 세션에 두면 1차에서 **범위 밖** 회의록을 본 사실이 승인과 함께
        사라지고, 그 턴의 유일한 `message_end` 는 재개 쪽이라 `refs` 에 안 섭니다.

        범위 안 회의록은 재개 때 리트리버가 다시 담아 스스로 복구되지만, 도구가 연 것은
        그 도구가 다시 안 돌아 복구되지 않습니다. **넓혔다는 알림이 정확히 그 부분입니다**
        (APP-482).

        ponytail: 프로세스 안에서만 삽니다. 승인 대기 중에 배포가 끼면 1차의 범위 밖
        근거를 잃습니다 -- 굳히려면 checkpoint 로 가야 하는데, interrupt 가 걸린 스레드에
        `aupdate_state` 로 쓰는 것이 그 interrupt 를 흐트러뜨리지 않는지 확인이 먼저입니다.
        """
        key = turn.turn_id or turn.chat_id
        refs = self._turn_refs.pop(key, {})
        self._turn_refs[key] = refs
        while len(self._turn_refs) > TURNS_KEPT:
            self._turn_refs.popitem(last=False)
        return refs

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        """굳어 있는 지점에 interrupt가 남아 있으면 그 승인 id입니다.

        세션을 안 엽니다 — 계측도 조회 창구도 필요 없고, 여는 순간 답하지 않은 실행 하나가
        지표에 남습니다.
        """
        graph = self._graph_for(self._policy.select(turn))
        snapshot = await graph.aget_state({"configurable": {"thread_id": turn.chat_id}})
        if not snapshot.interrupts:
            return None
        return approval_of(snapshot.interrupts[0].value).approval_id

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
