"""턴 하나를 스트리밍합니다. 승인으로 멈추고 같은 세션에서 이어집니다."""

import logging
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from typing import Any
from uuid import uuid4

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    NoteRef,
    TextDelta,
    ThinkingDelta,
    ToolStarted,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa.application.interfaces.agent import AgentSession
from heymoa.application.policies.failures import code_of
from heymoa.application.services.chat.citation_check import check_citations
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequestVo
from heymoa.infrastructure.agent.chatbot.citation_marks import cited_answer, claims_of
from heymoa.infrastructure.agent.chatbot.orchestrator import AgentGraph
from heymoa.infrastructure.agent.chatbot.providers.nodes.approval import (
    ASKED_AT,
    RESUME_APPROVAL_ID,
    RESUME_DECISION,
)
from heymoa.infrastructure.agent.chatbot.state import (
    MESSAGE_ID,
    MESSAGES,
    PLAN,
    READ_NOTES,
    REPLANS,
    TURN_CONTENT,
    AgentState,
)
from heymoa.infrastructure.agent.chatbot.stream.events import MODES, GraphEvents
from heymoa.infrastructure.observability import ERROR, OK
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["GraphSession", "asked_at_of", "to_approval_request"]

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
        clock: Callable[[], float] = time.time,
        *,
        phrases: Mapping[str, str] | None = None,
    ) -> None:
        self._phrases = phrases or {}
        self._graph = graph
        self._context = context
        self._events = events
        self._max_steps = max_steps
        self._clock = clock
        self._message_id = ""
        self._resumed_approval_id = ""

    async def stream(
        self, resume: ApprovalDecision | None = None
    ) -> AsyncGenerator[TurnEvent, None]:
        config = self._build_config()
        if resume is None:
            self._message_id = uuid4().hex
            yield TurnStarted(self._context.turn.chat_id, self._message_id)
        else:
            await self._resume_pending(config)
        try:
            async for event in self._run(config, self._build_payload(resume)):
                yield self._record_event(event)
            async for event in self._conclude_turn(config):
                yield self._record_event(event)
        except Exception as exc:
            yield self._record_event(self._report_failure(exc))

    def _report_failure(self, exc: Exception) -> TurnFailed:
        """턴을 끊은 예외를 남기고 사용자에게 보일 실패로 옮깁니다. 턴의 예외 경계는 여기 하나입니다."""
        turn = self._context.turn
        if isinstance(exc, DomainError):
            logger.warning(
                "Agent 턴을 거절로 끝냈습니다: chat_id=%s turn_id=%s error_type=%s %s",
                turn.chat_id,
                turn.turn_id,
                type(exc).__name__,
                failure_where(exc),
            )
            return TurnFailed(exc, self._phrases.get(f"code/chat/failure/{code_of(exc)}"))
        if isinstance(exc, GraphRecursionError):
            logger.warning(
                "Agent 턴이 한도를 넘었습니다: chat_id=%s turn_id=%s", turn.chat_id, turn.turn_id
            )
            return TurnFailed(
                DomainError(TOO_LONG), self._phrases.get("code/chat/failure/too_long")
            )
        logger.error(
            "Agent 턴이 실패했습니다: chat_id=%s turn_id=%s error_type=%s %s",
            turn.chat_id,
            turn.turn_id,
            type(exc).__name__,
            failure_where(exc),
        )
        return TurnFailed(DomainError(TEMPORARY), self._phrases.get("code/chat/failure/temporary"))

    def _record_event(self, event: TurnEvent) -> TurnEvent:
        """흘리는 것을 그대로 돌려주면서 세기만 합니다.

        사건을 내는 자리가 넷입니다. 자리마다 세는 코드를 두면 새 경로가 생길 때
        하나가 빠지고, 그 턴이 지표에서 사라집니다.
        """
        metrics = self._context.metrics
        metrics.count_event()
        if isinstance(event, TextDelta | ThinkingDelta):
            # 빈 델타와 공백만 있는 델타는 안 셉니다. 화면에 아무것도 안 뜹니다.
            #
            # 생각 문장도 산출물입니다. 화면에 뜨는 첫 글자가 계획 문장인 턴이 있고,
            # 본문만 세면 그 턴은 `first_token_ms` 가 비어서 가장 느린 경로가 지표에서
            # 사라집니다 -- 오케스트레이터가 말 없이 넘기고 provider 가 계획을 흘린 뒤
            # 승인에서 멈추는 흐름이 그렇습니다.
            shown = event.delta if isinstance(event, TextDelta) else event.text
            if shown.strip():
                metrics.mark_output()
            if shown.strip() and isinstance(event, TextDelta):
                metrics.mark_answer()
        elif isinstance(event, ToolStarted):
            metrics.count_tool(event.tool, event.args)
        elif isinstance(event, ApprovalRequested):
            metrics.approval_requested()
        elif isinstance(event, TurnFailed):
            metrics.outcome = ERROR
        elif isinstance(event, TurnFinished):
            metrics.outcome = OK
        return event

    async def _resume_pending(self, config: RunnableConfig) -> None:
        """멈춰 세운 그 호출의 결과를 이 조각이 낼 수 있게 해 두고, 기다린 시간을 잽니다.

        시작 사건은 승인 카드를 낸 앞 조각이 냈고, 번역기는 요청마다 새로 생깁니다.

        사람이 기다린 시간이 조각 사이에 있습니다. 조각마다 새로 재면 1차는 물어보자마자
        닫혀 0 이고 재개는 물어본 적이 없어 0 입니다 — 5분을 기다려도 둘 다 0 을 냅니다.
        카드가 payload 에 적은 시각으로 잽니다. 같은 조각 안에서 물었으면(테스트) 계측이
        스스로 잽니다.
        """
        metrics = self._context.metrics
        asked_here = metrics.approval_since is not None
        metrics.approval_resolved()
        snapshot = await self._graph.aget_state(config, subgraphs=True)
        self._events.continue_answer(_turn_content(snapshot))
        if not snapshot.interrupts:
            return
        value = snapshot.interrupts[0].value
        request = to_approval_request(value)
        self._resumed_approval_id = request.approval_id
        self._events.expect_result(request.tool_call_id)
        asked_at = asked_at_of(value)
        if not asked_here and asked_at is not None:
            metrics.approval_wait += max(0.0, self._clock() - asked_at)

    async def _run(
        self, config: RunnableConfig, payload: AgentState | Command[Any]
    ) -> AsyncGenerator[TurnEvent, None]:
        async for namespace, mode, item in self._graph.astream(
            payload,
            config=config,
            context=self._context,
            stream_mode=list(MODES),
            subgraphs=True,
        ):
            for event in self._events.translate_event(str(mode), tuple(namespace), item):
                yield event

    async def _conclude_turn(self, config: RunnableConfig) -> AsyncGenerator[TurnEvent, None]:
        """멈춘 이유가 승인이면 그것을, 아니면 완성된 답을 냅니다.

        `interrupts`는 서브그래프 안에서 올라온 것까지 최상위 snapshot에 보입니다.
        """
        snapshot = await self._graph.aget_state(config)
        if snapshot.interrupts:
            yield ApprovalRequested(to_approval_request(snapshot.interrupts[0].value))
            return
        values = snapshot.values if isinstance(snapshot.values, Mapping) else {}
        self._record_citations(values.get(MESSAGES, []))
        # 계약은 저장되는 답이 흘린 토큰을 이은 것과 같기를 요구합니다. 실제로 흘린 글로 냅니다.
        # 공백만 남은 답은 빈 답과 같게 다룹니다.
        content = self._events.streamed_answer.strip()
        if not content:
            yield TurnFailed(
                DomainError(NO_ANSWER), self._phrases.get("code/chat/failure/no_answer")
            )
            return
        yield TurnFinished(
            str(values.get(MESSAGE_ID, self._message_id)),
            content,
            _note_refs(values.get(READ_NOTES, {})),
        )

    def _record_citations(self, messages: list[Any]) -> None:
        """이번 턴 답의 표식 있는 전문으로 인용 그림자 관문을 돌려 셉니다. 막지 않습니다."""
        check = check_citations(claims_of(cited_answer(messages)), self._context.references)
        self._context.metrics.record_citations(check.claims, check.uncited, check.unknown)

    def _build_payload(self, resume: ApprovalDecision | None) -> AgentState | Command[Any]:
        if resume is not None:
            # 사람이 답한 카드의 id 를 같이 싣습니다. 승인 노드는 재개 때 다시 돌아 새 id 를 만들기 때문에,
            # server 가 승인 행에 묶은 id 는 이 값뿐입니다.
            return Command(
                resume={
                    RESUME_DECISION: resume.value,
                    RESUME_APPROVAL_ID: self._resumed_approval_id,
                }
            )
        payload: AgentState = {
            MESSAGES: [HumanMessage(self._context.turn.message)],
            MESSAGE_ID: self._message_id,
            TURN_CONTENT: "",
            READ_NOTES: {},
            PLAN: [],
            REPLANS: 0,
        }
        return payload

    def _build_config(self) -> RunnableConfig:
        # `configurable`에는 thread_id만 둡니다. 여기 넣은 스칼라는 checkpoint에
        # 영속화돼서, 크리덴셜이 섞이면 DB에 남습니다.
        return {
            "configurable": {"thread_id": self._context.turn.chat_id},
            "recursion_limit": self._max_steps,
            "max_concurrency": 1,
        }


def _note_refs(read_notes: Mapping[str, str]) -> tuple[NoteRef, ...]:
    """이 턴에 실제로 본 회의록입니다. 승인을 건너온 것까지 state 가 들고 있습니다.

    범위 밖을 봤다는 알림이 이 줄입니다. 조회 도구는 범위 밖을 막지 않으므로, 범위 밖
    회의록이 여기 서는 것이 곧 알림이라 새 프레임을 안 만듭니다.
    """
    return tuple(NoteRef(id=note_id, title=str(title)) for note_id, title in read_notes.items())


def asked_at_of(value: Any) -> float | None:
    """카드가 payload 에 적은 시각입니다. 옛 checkpoint 에는 없을 수 있습니다."""
    payload = value if isinstance(value, Mapping) else {}
    asked = payload.get(ASKED_AT)
    return float(asked) if isinstance(asked, int | float) else None


def _turn_content(snapshot: Any) -> str:
    """멈춘 자리의 저장되는 답입니다. 하위 agent 안에서 멈췄으면 그 안의 값이 그 agent 가 흘린 진행 문장까지 갖습니다."""
    for task in snapshot.tasks:
        if task.state is not None and not isinstance(task.state, Mapping):
            inner = _turn_content(task.state)
            if inner:
                return inner
    values = snapshot.values if isinstance(snapshot.values, Mapping) else {}
    return str(values.get(TURN_CONTENT, ""))


def to_approval_request(value: Any) -> ApprovalRequestVo:
    """interrupt가 실어 보낸 것을 승인 요청으로 읽습니다. 읽는 자리가 둘이라 여기 있습니다."""
    payload = value if isinstance(value, Mapping) else {}
    return ApprovalRequestVo(
        approval_id=str(payload.get("approval_id", "")),
        tool_call_id=str(payload.get("tool_call_id", "")),
        tool=str(payload.get("tool", "")),
        summary=str(payload["summary"]) if payload.get("summary") is not None else None,
        card=payload["card"] if isinstance(payload.get("card"), Mapping) else None,
    )
