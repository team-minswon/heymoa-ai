"""턴 하나를 스트리밍합니다. 승인으로 멈추고 같은 세션에서 이어집니다."""

import logging
from collections.abc import AsyncGenerator, Mapping
from typing import Any
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    TextDelta,
    ToolStarted,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest
from heymoa.infrastructure.agent.orchestrator import AgentGraph
from heymoa.infrastructure.agent.state import MESSAGE_ID, MESSAGES, TURN_CONTENT, AgentState
from heymoa.infrastructure.agent.stream.events import GraphEvents
from heymoa.infrastructure.observability import ERROR, OK
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["GraphSession"]

logger = logging.getLogger(__name__)

NO_ANSWER = "답변을 만들지 못했습니다."
TOO_LONG = "대화가 너무 길어져 이 턴을 끝내지 못했습니다. 질문을 좁혀서 다시 물어봐 주세요."
TEMPORARY = "일시적인 오류가 났습니다."


class GraphSession(AgentSession):
    def __init__(
        self,
        graph: AgentGraph,
        context: AgentContext,
        events: GraphEvents,
        max_steps: int,
        callbacks: list[Any],
    ) -> None:
        self._graph = graph
        self._context = context
        self._events = events
        self._max_steps = max_steps
        self._callbacks = callbacks
        self._message_id = ""

    async def stream(
        self, resume: ApprovalDecision | None = None
    ) -> AsyncGenerator[TurnEvent, None]:
        config = self._config()
        if resume is None:
            self._message_id = uuid4().hex
            yield TurnStarted(self._message_id)
        try:
            async for event in self._run(config, self._payload(resume)):
                yield self._counted(event)
            async for event in self._conclude(config):
                yield self._counted(event)
        except DomainError as exc:
            yield self._counted(TurnFailed(exc))
        except GraphRecursionError:
            logger.warning("Agent 턴이 한도를 넘었습니다: chat_id=%s", self._context.turn.chat_id)
            yield self._counted(TurnFailed(DomainError(TOO_LONG)))
        except Exception:
            logger.exception("Agent 턴이 실패했습니다: chat_id=%s", self._context.turn.chat_id)
            yield self._counted(TurnFailed(DomainError(TEMPORARY)))

    def _counted(self, event: TurnEvent) -> TurnEvent:
        """흘리는 것을 그대로 돌려주면서 계측만 합니다.

        **모든 종료 경로가 이 한 자리를 지나갑니다.** 사건을 내는 자리가 넷(정상·도메인
        실패·한도 초과·그 밖)이라, 각 자리에 세는 코드를 두면 새 경로가 생길 때 하나가
        빠지고 그 턴은 지표에서 조용히 사라집니다.
        """
        metrics = self._context.metrics
        metrics.count_event()
        if isinstance(event, TextDelta):
            # **내용이 있는 것만 첫 산출물로 셉니다.** `TurnStarted`는 모델을 부르기도 전에
            # 나가서 항상 0에 가깝고 아무것도 안 알려줍니다.
            if event.delta:
                metrics.mark_output()
        elif isinstance(event, ToolStarted):
            metrics.count_tool()
        elif isinstance(event, TurnFailed):
            metrics.outcome = ERROR
        elif isinstance(event, TurnFinished):
            metrics.outcome = OK
        return event

    async def _run(
        self, config: RunnableConfig, payload: AgentState | Command[Any]
    ) -> AsyncGenerator[TurnEvent, None]:
        async for namespace, mode, item in self._graph.astream(
            payload,
            config=config,
            context=self._context,
            stream_mode=[MESSAGES, "updates"],
            subgraphs=True,
        ):
            translate = self._events.messages if mode == MESSAGES else self._events.updates
            for event in translate(tuple(namespace), item):
                yield event

    async def _conclude(self, config: RunnableConfig) -> AsyncGenerator[TurnEvent, None]:
        """멈춘 이유가 승인이면 그것을, 아니면 완성된 답을 냅니다.

        `interrupts`는 서브그래프 안에서 올라온 것까지 최상위 snapshot에 보입니다.
        """
        snapshot = await self._graph.aget_state(config)
        if snapshot.interrupts:
            yield ApprovalRequested(_approval(snapshot.interrupts[0].value))
            return
        values = snapshot.values if isinstance(snapshot.values, Mapping) else {}
        content = str(values.get(TURN_CONTENT, ""))
        if not content:
            raise DomainError(NO_ANSWER)
        yield TurnFinished(str(values.get(MESSAGE_ID, self._message_id)), content)

    def _payload(self, resume: ApprovalDecision | None) -> AgentState | Command[Any]:
        if resume is not None:
            return Command(resume=resume.value)
        payload: AgentState = {
            MESSAGES: [HumanMessage(self._context.turn.message)],
            MESSAGE_ID: self._message_id,
            TURN_CONTENT: "",
        }
        return payload

    def _config(self) -> RunnableConfig:
        # `configurable`에는 thread_id만 둡니다. 여기 넣은 스칼라는 checkpoint
        # metadata로 영속화돼서, 크리덴셜이 섞이면 DB에 남습니다.
        #
        # `metadata`는 영속화돼도 되는 것뿐입니다 — feature와 run_key로 Langfuse에서
        # 갈라 봅니다. 콜백은 턴 하나짜리라 `runner`가 만들어 넘깁니다.
        return {
            "configurable": {"thread_id": self._context.turn.chat_id},
            "recursion_limit": self._max_steps,
            "metadata": self._context.metrics.as_metadata(),
            "callbacks": self._callbacks,
        }


def _approval(value: Any) -> ApprovalRequest:
    payload = value if isinstance(value, Mapping) else {}
    return ApprovalRequest(
        approval_id=str(payload.get("approval_id", "")),
        tool_call_id=str(payload.get("tool_call_id", "")),
        tool=str(payload.get("tool", "")),
        summary=str(payload["summary"]) if payload.get("summary") is not None else None,
    )
