"""채팅 그래프.

**노드는 둘이고 루프가 있습니다.** `agent`가 도구를 부르면 `tools`가 실행하고 다시 `agent`로
돌아옵니다. 쓰기 도구는 `tools` 안에서 `interrupt()`로 멈춰 승인을 기다립니다.

이 파일의 급소는 **무엇이 checkpoint에 남는가**입니다. `AsyncPostgresSaver`가 state를
통째로 DB에 씁니다.

| 무엇 | checkpoint에 | 왜 |
|---|---|---|
| 주입 컨텍스트(전사·노트 목록) | **안 남습니다** | 노드 안 로컬 변수입니다. 컨텍스트 조립을 별도 노드로 빼지 않는 이유가 이것입니다 |
| 크리덴셜 | **안 남습니다** | `runtime.context`로만 흐릅니다 (규칙 3) |
| **도구 결과(`ToolMessage`)** | **남습니다** | 도구 루프를 쓰는 이상 `messages`에 들어가는 게 불가피합니다 |

마지막 줄이 APP-108에서 뒤집힌 결정입니다. `notes.read`는 노트 전사 전문을 하나의
`ToolMessage`로 넣어서, **그 chat의 모든 후속 턴 프롬프트에 계속 실려 나갑니다.**

ponytail: 도구 결과를 안 자릅니다. 대화가 길어지면 프롬프트가 계속 커집니다 —
턴 수나 토큰이 문제로 관측되면 오래된 `ToolMessage`를 요약으로 접습니다
"""

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from langchain_core.messages import (
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import ToolCall
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Command

from heymoa_ai.chat.adapters.approval import InProcessApprovalRegistry
from heymoa_ai.chat.adapters.approval_gate import ApprovalRequest, approve, needs_approval
from heymoa_ai.chat.adapters.events import clamped, failed, mark_failure, text_of, tool_events
from heymoa_ai.chat.adapters.profiles import PROFILES, select_profile
from heymoa_ai.chat.adapters.runtime import ChatContext
from heymoa_ai.chat.adapters.server.client import HttpContextClient
from heymoa_ai.chat.adapters.tools.registry import tools_for
from heymoa_ai.chat.adapters.tools.types import ChatDeps
from heymoa_ai.chat.domain.entities import (
    ApprovalDecision,
    ApprovalRequested,
    ApprovalResolved,
    ChatTurn,
    ChatTurnEvent,
    TextDelta,
    ToolStarted,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.chat.domain.ports import ApprovalRegistry
from heymoa_ai.chat.domain.rules import ProfileKey
from heymoa_ai.platform.llm.graph_runtime import GraphRuntime, ToolCallingModel
from heymoa_ai.platform.llm.models import CachedPrompt
from heymoa_ai.platform.observability.metrics import TurnMetrics

__all__ = ["ChatContext", "ChatInput", "ChatState", "LangGraphChatAgent"]

logger = logging.getLogger(__name__)

FEATURE = "chat"
"""Langfuse 프로젝트 하나에 분석과 채팅이 같이 쌓입니다. 이 값으로 갈라 봅니다."""

RUN_NAME = "chat-turn"

TOOLS_NODE = "tools"

ROUTE_NODE = "select-profile"
"""**profile 선택이 그래프 안에 있습니다.**

밖에서 정해 payload로 넣으면 trace에 단계로 안 남아서, 어느 profile로 돌았는지 보려면
로그를 따로 봐야 합니다. profile마다 흐름을 다르게 줘야 할 때 붙일 자리도 없습니다.
"""

RECURSION_LIMIT = 12
"""**LangGraph 기본값은 25가 아니라 10007입니다** (`LANGGRAPH_DEFAULT_RECURSION_LIMIT`).

안 걸면 도구를 계속 부르는 모델 하나가 한 턴에 LLM을 5000번, heymoa-server를 10000번
호출합니다. 그동안 SSE는 열린 채입니다. 12면 도구 왕복 다섯 번쯤입니다.
"""


class ChatInput(TypedDict):
    """그래프를 부를 때 넣는 것입니다.

    `profile_key`가 없는 것이 핵심입니다 — **`select-profile` 노드가 정합니다.**
    밖에서 넣을 수 있게 두면 판정이 두 벌이 됩니다.
    """

    messages: list[AnyMessage]


class ChatState(TypedDict):
    """**checkpoint에 남는 전부입니다.** 여기 넣는 것은 DB에 쓴다는 뜻입니다."""

    messages: Annotated[list[AnyMessage], add_messages]
    profile_key: ProfileKey
    """`Literal`이라 `PROFILES` 키와 갈라지면 mypy가 잡습니다. 런타임 값은 그대로 문자열이라
    기존 checkpoint가 그대로 읽힙니다."""


class _ProfileChosen(TypedDict):
    """`select-profile` 노드가 상태에 적는 것 전부입니다."""

    profile_key: ProfileKey


type _Graph = CompiledStateGraph[ChatState, ChatContext, ChatInput, ChatState]
type _Payload = ChatInput | Command[str]
"""첫 실행은 메시지를, 승인 재개는 `Command`를 넣습니다."""


class LangGraphChatAgent:
    def __init__(
        self,
        runtime: GraphRuntime[ToolCallingModel],
        context_client: HttpContextClient,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        deps: ChatDeps | None = None,
        approvals: ApprovalRegistry | None = None,
    ) -> None:
        self._runtime = runtime
        self._model = runtime.model
        self._context = context_client
        self._deps = deps
        self._approvals = approvals or InProcessApprovalRegistry()
        # checkpointer가 없으면 `interrupt()`가 아예 못 돕니다 — 상태를 저장할 곳이 없습니다.
        # 그래서 승인 확인도 건너뜁니다 (`aget_state`가 터집니다).
        self._can_interrupt = checkpointer is not None
        self._graph = self._build(checkpointer)

    async def stream(self, turn: ChatTurn) -> AsyncIterator[ChatTurnEvent]:
        """한 턴을 흘리면서 **얼마나 걸렸는지 잽니다** (APP-199).

        측정을 `_events` 바깥에 두는 이유는 그 안이 성공·실패·승인 대기로 여러 곳에서
        끝나기 때문입니다. `finally`로 감싸면 **모든 종료 경로가 한 자리를 지나갑니다** —
        클라이언트가 끊어 제너레이터가 닫히는 경우까지 포함해서요. 그 경우가 오히려
        "얼마나 기다리다 떠났나"라 값이 나갑니다.
        """
        metrics = TurnMetrics(feature=FEATURE, run_key=turn.chat_id)
        # 이 턴 전용 콜백입니다. 끝난 뒤 여기서 trace id를 되받습니다.
        callbacks = self._runtime.callback_factory()
        # 기본값이 `aborted`입니다. 종료 이벤트를 못 보고 끝나면 그게 사실입니다.
        outcome = "aborted"
        try:
            async for event in self._events(turn, callbacks):
                metrics.count_event()
                if isinstance(event, TextDelta):
                    # **내용이 있는 것만 첫 산출물로 셉니다.** `message_start`는 LLM을
                    # 부르기도 전에 나가서 항상 0에 가깝고 아무것도 안 알려줍니다.
                    if event.delta:
                        metrics.mark_output()
                elif isinstance(event, ToolStarted):
                    metrics.count_tool()
                elif isinstance(event, TurnFailed):
                    outcome = "error"
                elif isinstance(event, TurnFinished):
                    outcome = "ok"
                yield event
        finally:
            metrics.bind_trace(callbacks)
            metrics.done(outcome)

    async def _events(self, turn: ChatTurn, callbacks: list[Any]) -> AsyncIterator[ChatTurnEvent]:
        """토큰을 흘리고 마지막에 전문을 한 번 더 냅니다.

        `stream_mode="messages"` 하나만 씁니다. `updates`를 같이 켜면 같은 텍스트가
        두 경로로 들어오고, 어긋날 때 어느 쪽이 맞는지 정할 근거가 없습니다.
        """
        message_id = uuid4().hex
        yield TurnStarted(chat_id=turn.chat_id, message_id=message_id)

        # 같은 순수 함수를 trace 태그용으로 한 번 더 부릅니다. **판정의 주인은
        # `select-profile` 노드**이고 여기는 Langfuse에서 거를 이름만 씁니다.
        profile = select_profile(turn.chat_kind, turn.scope)
        config = _run_config(turn, profile.key, callbacks)
        parts: list[str] = []
        seen: set[str] = set()
        context = ChatContext(turn=turn, excludes_current_note=profile.excludes_current_note)
        # `profile_key`를 안 넣습니다. `select-profile` 노드가 정합니다.
        payload: _Payload = {"messages": [HumanMessage(turn.message)]}
        try:
            # **승인 때문에 루프입니다.** 쓰기 도구가 `interrupt()`를 부르면 astream이 조용히
            # 끝나므로, 승인을 받아 `Command(resume=…)`로 다시 돌립니다.
            while True:
                async for event in self._stream_once(payload, config, context, parts, seen):
                    yield event
                approval = await self._pending_approval(config)
                if approval is None:
                    break
                decision: ApprovalDecision = "REJECTED"
                async for event in self._await_decision(turn.chat_id, approval):
                    if isinstance(event, ApprovalResolved):
                        decision = event.decision
                    yield event
                payload = Command(resume=decision)
        except Exception as exc:
            # 여기서 안 잡으면 SSE가 종료 이벤트 없이 끊깁니다. web은 응답을 기다리다
            # 타임아웃으로만 알게 되고, server는 무엇이 실패했는지 못 받습니다.
            yield failed(turn.chat_id, exc)
            return

        yield TurnFinished(message_id=message_id, content="".join(parts))

    async def _stream_once(
        self,
        payload: _Payload,
        config: RunnableConfig,
        context: ChatContext,
        parts: list[str],
        seen: set[str],
    ) -> AsyncIterator[ChatTurnEvent]:
        """그래프를 한 번 돌리며 토큰과 도구 사건을 흘립니다.

        **두 모드가 서로 다른 것을 봅니다.** 텍스트는 `messages`에서만, 도구 사건은
        `updates`에서만 가져옵니다 — 같은 값이 두 경로로 들어오지 않아서 APP-76이
        걱정한 "어느 쪽이 맞나"가 생기지 않습니다.

        `seen`을 호출자가 들고 있는 이유는 **승인 재개 때 노드가 처음부터 다시
        실행되기 때문**입니다. 여기서 만들면 같은 tool_call이 두 번 흘러갑니다.
        """
        async for mode, item in self._graph.astream(
            payload, config=config, context=context, stream_mode=["messages", "updates"]
        ):
            if mode == "messages":
                delta = text_of(item[0])
                if delta:
                    parts.append(delta)
                    yield TextDelta(delta=delta)
                continue
            for event in tool_events(item, seen, TOOLS_NODE):
                yield event

    async def _pending_approval(self, config: RunnableConfig) -> ApprovalRequest | None:
        """승인 대기가 있으면 그 payload를, 없으면 `None`을 돌려줍니다.

        `interrupt`는 `messages` 모드에 안 나옵니다 — 상태에서 꺼냅니다.
        `updates`를 켜지 않는 이유는 APP-76 결정 그대로입니다.
        """
        if not self._can_interrupt:
            return None
        pending = (await self._graph.aget_state(config)).interrupts
        return ApprovalRequest.of(dict(pending[0].value)) if pending else None

    async def _await_decision(
        self, chat_id: str, request: ApprovalRequest
    ) -> AsyncIterator[ChatTurnEvent]:
        """승인 카드를 흘리고 결정을 기다립니다.

        **알리기 전에 자리를 잡습니다.** 순서가 반대면 먼저 온 승인이 404를 받고,
        스트림은 그걸 모른 채 타임아웃을 다 기다린 뒤 거절로 끝냅니다.
        """
        self._approvals.register(chat_id, request.approvalId)
        yield ApprovalRequested(
            approval_id=request.approvalId,
            tool_call_id=request.toolCallId,
            tool=request.tool,
            summary=request.summary,
        )
        decision = await self._approvals.wait(chat_id, request.approvalId)
        yield ApprovalResolved(approval_id=request.approvalId, decision=decision)

    def _build(self, checkpointer: BaseCheckpointSaver[Any] | None) -> _Graph:
        graph = StateGraph(ChatState, context_schema=ChatContext, input_schema=ChatInput)
        graph.add_node(ROUTE_NODE, _route_profile)
        graph.add_node("agent", self._agent)
        graph.add_node(TOOLS_NODE, self._tools)
        graph.add_edge(START, ROUTE_NODE)
        graph.add_edge(ROUTE_NODE, "agent")
        graph.add_conditional_edges("agent", _route, {TOOLS_NODE: TOOLS_NODE, END: END})
        graph.add_edge(TOOLS_NODE, "agent")
        return graph.compile(checkpointer=checkpointer)

    def _allowed(self, state: ChatState, turn: ChatTurn) -> list[BaseTool]:
        """**바인딩과 실행이 같은 집합을 봐야 합니다.**

        `ToolNode`에 도구를 통째로 달아두면 모델이 바인딩 안 된 이름을 불러도 실행됩니다.
        게다가 `ToolNode`는 이름이 틀리면 **등록된 도구 목록 전체를 에러 메시지로 알려줍니다** —
        이름 하나만 지어내 보면 나머지를 다 알아냅니다.

        지금은 셋 다 read라 피해가 작지만, APP-79에서 `kind="write"`가 들어오면
        이 경로가 그대로 **승인 게이트 우회로**가 됩니다. 게이트는 실행 노드에 있어야 합니다.
        """
        profile = PROFILES[state["profile_key"]]
        if not profile.tools or self._deps is None:
            return []
        return tools_for(self._deps, turn.credentials, profile.tools)

    async def _tools(self, state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, Any]:
        """이 턴에 허용된 도구만 달아 실행합니다. **쓰기 도구는 여기서 멈춥니다.**

        `ToolNode`를 매 턴 새로 만듭니다 — profile과 자격이 요청마다 다른데
        그래프는 한 번만 컴파일되기 때문입니다. 도구 객체 생성은 함수 호출 몇 번입니다.

        게이트가 **바인딩이 아니라 여기** 있는 이유는 APP-108 리뷰 결론입니다 —
        `bind_tools`에 걸면 모델이 도구 이름을 지어내 부르는 경로로 그대로 우회됩니다.
        """
        last = state["messages"][-1]
        calls: list[ToolCall] = list(getattr(last, "tool_calls", None) or [])
        rejected = [c for c in calls if needs_approval(c) and not approve(c)]
        allowed_calls = [c for c in calls if c["id"] not in {r["id"] for r in rejected}]

        messages: list[BaseMessage] = [
            ToolMessage(
                content="입력자가 이 작업을 거절했습니다. 실행하지 않았습니다.",
                tool_call_id=str(call["id"]),
                name=call["name"],
            )
            for call in rejected
        ]
        if allowed_calls:
            # 거절된 호출을 뺀 메시지로 실행합니다 — 안 빼면 거절한 것까지 돕니다.
            trimmed = last.model_copy(update={"tool_calls": allowed_calls})
            node = ToolNode(self._allowed(state, runtime.context.turn))
            result: dict[str, Any] = await node.ainvoke(
                {**state, "messages": [*state["messages"][:-1], trimmed]}
            )
            messages.extend(mark_failure(clamped(m)) for m in result.get("messages", []))
        return {"messages": messages}

    async def _agent(self, state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, Any]:
        """조립한 컨텍스트는 **로컬 변수로만 존재합니다.** 반환값만 checkpoint에 남습니다."""
        turn = runtime.context.turn
        profile = PROFILES[state["profile_key"]]
        prefix = await profile.context.assemble(self._context, turn)
        resolved = await self._runtime.resolve(profile.prompt_name, profile.instruction)
        system = CachedPrompt(prefix=prefix, instruction=resolved.text).render()
        model = self._model
        # **연동 안 된 도구는 모델에게 아예 안 보입니다.** 없는 도구를 부르고 실패하는 것보다
        # 낫습니다. profile마다 범위가 다릅니다 — `note`는 외부 연동만 보고 내부 검색은 뺍니다.
        # 같은 집합을 `_tools`가 실행에서도 씁니다 — 둘이 갈라지면 게이트가 뚫립니다.
        if bound := self._allowed(state, turn):
            model = self._model.bind_tools(bound)
        if resolved.langfuse_prompt is not None and isinstance(model, Runnable):
            # 링크는 template의 on_chain_start에서만 등록됩니다 (LLM config metadata는 strip만 됨).
            # `from_template`이 아니라 `from_messages`+메시지 인스턴스를 쓰는 이유:
            #   `from_template`은 과거 링크를 깨뜨린 이슈(langfuse#5374)가 있고,
            #   메시지 인스턴스는 content의 `{}`를 변수로 오해하지 않습니다(전사 중괄호 안전).
            template = ChatPromptTemplate.from_messages(
                [SystemMessage(system), MessagesPlaceholder("messages")]
            )
            template.metadata = {"langfuse_prompt": resolved.langfuse_prompt}
            reply = await (template | model).ainvoke({"messages": state["messages"]})
        else:
            reply = await model.ainvoke([SystemMessage(system), *state["messages"]])
        return {"messages": [reply]}


def _run_config(turn: ChatTurn, profile_key: ProfileKey, callbacks: list[Any]) -> RunnableConfig:
    """한 턴을 어떻게 돌릴지입니다. 승인으로 재개할 때도 **같은 설정을 다시 씁니다** —
    `thread_id`가 달라지면 대화가 갈라집니다.

    `toolCredentials`는 여기 안 들어갑니다. `configurable`에 문자열로 넣어도
    checkpoint metadata에 영속화됩니다 — 크리덴셜은 runtime context로만 흐릅니다.
    """
    return {
        "configurable": {"thread_id": turn.chat_id},
        "recursion_limit": RECURSION_LIMIT,
        "run_name": RUN_NAME,
        "metadata": {
            "feature": FEATURE,
            "chat_id": turn.chat_id,
            "profile": profile_key,
            "langfuse_tags": [FEATURE],
        },
        "callbacks": callbacks,
    }


def _route_profile(state: ChatState, runtime: Runtime[ChatContext]) -> _ProfileChosen:
    """`(chatKind, scope)`로 profile을 정합니다. **그래프의 첫 단계입니다.**

    규칙 자체는 `profiles.select_profile`에 있습니다. 여기는 그것을 상태에 적을 뿐이라
    판정이 두 벌이 되지 않습니다.
    """
    turn = runtime.context.turn
    return {"profile_key": select_profile(turn.chat_kind, turn.scope).key}


def _route(state: ChatState) -> str:
    """마지막 메시지에 도구 호출이 있으면 실행하고, 없으면 끝냅니다."""
    last = state["messages"][-1] if state["messages"] else None
    return TOOLS_NODE if getattr(last, "tool_calls", None) else END
