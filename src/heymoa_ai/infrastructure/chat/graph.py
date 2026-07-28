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

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import replace
from typing import Annotated, Any, TypedDict
from uuid import uuid4

import openai
from langchain_core.messages import (
    AIMessageChunk,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from heymoa_ai.application.errors import CONTEXT_UNAVAILABLE, INTERNAL, LLM_PROVIDER_ERROR
from heymoa_ai.domain.entities.chat import (
    ApprovalDecision,
    ApprovalRequested,
    ApprovalResolved,
    ChatTurn,
    ChatTurnEvent,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.domain.ports.chat import ApprovalRegistry
from heymoa_ai.infrastructure.chat.approval import InProcessApprovalRegistry
from heymoa_ai.infrastructure.chat.profiles import PROFILES, select_profile
from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.registry import (
    WRITE_TOOLS,
    clamp,
    contract_name,
    tools_for,
)
from heymoa_ai.infrastructure.chat.tools.result import ToolResult
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.llm import CachedPrompt
from heymoa_ai.infrastructure.metrics import TurnMetrics
from heymoa_ai.infrastructure.prompts import resolve_prompt
from heymoa_ai.infrastructure.tsid import tsid

__all__ = ["ChatContext", "ChatState", "LangGraphChatAgent"]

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


class ChatState(TypedDict):
    """**checkpoint에 남는 전부입니다.** 여기 넣는 것은 DB에 쓴다는 뜻입니다."""

    messages: Annotated[list[AnyMessage], add_messages]
    profile_key: str


class LangGraphChatAgent:
    def __init__(
        self,
        model: Any,
        context_client: HttpContextClient,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        callback_factory: Callable[[], list[Any]] | None = None,
        deps: ChatDeps | None = None,
        approvals: ApprovalRegistry | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._model = model
        self._context = context_client
        # **턴마다 새 핸들러를 받습니다.** 하나를 나눠 쓰면 `last_trace_id`가 남의
        # 턴을 가리켜서 지연 점수가 엉뚱한 trace에 붙습니다.
        self._callback_factory = callback_factory or list
        self._deps = deps
        self._approvals = approvals or InProcessApprovalRegistry()
        self._settings = settings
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
        callbacks = self._callback_factory()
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
        config = {
            "configurable": {"thread_id": turn.chat_id},
            "recursion_limit": RECURSION_LIMIT,
            "run_name": RUN_NAME,
            "metadata": {
                "feature": FEATURE,
                "chat_id": turn.chat_id,
                "profile": profile.key,
                "langfuse_tags": [FEATURE],
            },
            "callbacks": callbacks,
        }
        parts: list[str] = []
        seen: set[str] = set()
        context = ChatContext(turn=turn, excludes_current_note=profile.excludes_current_note)
        # `profile_key`를 안 넣습니다. `select-profile` 노드가 정합니다.
        payload: Any = {"messages": [HumanMessage(turn.message)]}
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
            yield _failed(turn.chat_id, exc)
            return

        yield TurnFinished(message_id=message_id, content="".join(parts))

    async def _stream_once(
        self,
        payload: Any,
        config: dict[str, Any],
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
                delta = _text_of(item[0])
                if delta:
                    parts.append(delta)
                    yield TextDelta(delta=delta)
                continue
            for event in _tool_events(item, seen):
                yield event

    async def _pending_approval(self, config: dict[str, Any]) -> dict[str, Any] | None:
        """승인 대기가 있으면 그 payload를, 없으면 `None`을 돌려줍니다.

        `interrupt`는 `messages` 모드에 안 나옵니다 — 상태에서 꺼냅니다.
        `updates`를 켜지 않는 이유는 APP-76 결정 그대로입니다.
        """
        if not self._can_interrupt:
            return None
        pending = (await self._graph.aget_state(config)).interrupts
        return dict(pending[0].value) if pending else None

    async def _await_decision(
        self, chat_id: str, request: dict[str, Any]
    ) -> AsyncIterator[ChatTurnEvent]:
        """승인 카드를 흘리고 결정을 기다립니다.

        **알리기 전에 자리를 잡습니다.** 순서가 반대면 먼저 온 승인이 404를 받고,
        스트림은 그걸 모른 채 타임아웃을 다 기다린 뒤 거절로 끝냅니다.
        """
        approval_id = str(request["approvalId"])
        self._approvals.register(chat_id, approval_id)
        yield ApprovalRequested(
            approval_id=approval_id,
            tool_call_id=str(request["toolCallId"]),
            tool=str(request["tool"]),
            summary=request.get("summary"),
        )
        decision = await self._approvals.wait(chat_id, approval_id)
        yield ApprovalResolved(approval_id=approval_id, decision=decision)

    def _build(self, checkpointer: BaseCheckpointSaver[Any] | None) -> Any:
        graph = StateGraph(ChatState, context_schema=ChatContext)
        graph.add_node(ROUTE_NODE, _route_profile)
        graph.add_node("agent", self._agent)
        graph.add_node(TOOLS_NODE, self._tools)
        graph.add_edge(START, ROUTE_NODE)
        graph.add_edge(ROUTE_NODE, "agent")
        graph.add_conditional_edges("agent", _route, {TOOLS_NODE: TOOLS_NODE, END: END})
        graph.add_edge(TOOLS_NODE, "agent")
        return graph.compile(checkpointer=checkpointer)

    def _allowed(self, state: ChatState, turn: ChatTurn) -> list[Any]:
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
        calls = list(getattr(last, "tool_calls", []) or [])
        rejected = [c for c in calls if _needs_approval(c) and not _approve(c)]
        allowed_calls = [c for c in calls if c["id"] not in {r["id"] for r in rejected}]

        messages: list[Any] = [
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
            messages.extend(_mark_failure(_clamped(m)) for m in result.get("messages", []))
        return {"messages": messages}

    async def _agent(self, state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, Any]:
        """조립한 컨텍스트는 **로컬 변수로만 존재합니다.** 반환값만 checkpoint에 남습니다."""
        turn = runtime.context.turn
        profile = PROFILES[state["profile_key"]]
        prefix = await profile.context.assemble(self._context, turn)
        # 동기 SDK 호출입니다. `to_thread`로 빼야 냉시작·캐시 미스에서 Langfuse 조회가
        # 이벤트 루프를 붙들어 같은 워커의 다른 SSE 응답을 지연시키지 않습니다.
        resolved = await asyncio.to_thread(
            resolve_prompt, profile.prompt_name, profile.instruction, self._settings
        )
        system = CachedPrompt(prefix=prefix, instruction=resolved.text).render()
        model = self._model
        # **연동 안 된 도구는 모델에게 아예 안 보입니다.** 없는 도구를 부르고 실패하는 것보다
        # 낫습니다. `note` profile은 그 노트를 통째로 갖고 있어서 도구가 없습니다.
        # 같은 집합을 `_tools`가 실행에서도 씁니다 — 둘이 갈라지면 게이트가 뚫립니다.
        if bound := self._allowed(state, turn):
            model = self._model.bind_tools(bound)
        if resolved.langfuse_prompt is not None:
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


def _failed(chat_id: str, exc: BaseException) -> TurnFailed:
    """실패를 계약 코드로 옮깁니다.

    **예외 원문을 `message`에 넣지 않습니다.** 계약이 "UI 표시 가능한 사유"라고 정했는데
    `the connection is closed` 같은 영문이 그대로 유저 화면에 뜹니다. 원문은 로그에만.
    """
    if isinstance(exc, GraphRecursionError):
        logger.warning("도구 루프가 한계를 넘었습니다: chat_id=%s", chat_id)
        return TurnFailed(code=INTERNAL, message="자료를 너무 많이 찾다가 멈췄습니다")
    if isinstance(exc, ContextUnavailableError):
        logger.warning("컨텍스트를 못 가져왔습니다: chat_id=%s %s", chat_id, exc)
        return TurnFailed(code=CONTEXT_UNAVAILABLE, message="회의 컨텍스트를 가져오지 못했습니다")
    logger.exception("채팅 턴이 실패했습니다: chat_id=%s", chat_id, exc_info=exc)
    if isinstance(exc, openai.OpenAIError):
        return TurnFailed(code=LLM_PROVIDER_ERROR, message="답변을 만들지 못했습니다")
    return TurnFailed(code=INTERNAL, message="일시적인 오류가 났습니다")


def _route_profile(state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, str]:
    """`(chatKind, scope)`로 profile을 정합니다. **그래프의 첫 단계입니다.**

    규칙 자체는 `profiles.select_profile`에 있습니다. 여기는 그것을 상태에 적을 뿐이라
    판정이 두 벌이 되지 않습니다.
    """
    turn = runtime.context.turn
    return {"profile_key": select_profile(turn.chat_kind, turn.scope).key}


def _text_of(chunk: Any) -> str:
    """멀티모달 content는 리스트로 옵니다. 문자열만 이어붙입니다."""
    if not isinstance(chunk, AIMessageChunk):
        return ""
    content = chunk.content
    if isinstance(content, str):
        return content
    return "".join(part for part in content if isinstance(part, str))


def _route(state: ChatState) -> str:
    """마지막 메시지에 도구 호출이 있으면 실행하고, 없으면 끝냅니다."""
    last = state["messages"][-1] if state["messages"] else None
    return TOOLS_NODE if getattr(last, "tool_calls", None) else END


def _needs_approval(call: dict[str, Any]) -> bool:
    return str(call.get("name")) in WRITE_TOOLS


def _approve(call: dict[str, Any]) -> bool:
    """**도구 실행보다 앞에 있어야 합니다.** 뒤에 두면 이미 이슈가 생긴 뒤에 승인을 묻습니다.

    `approvalId`를 여기서 만들어 payload에 담습니다 — 재개가 다른 HTTP 요청이라
    메모리에만 두면 못 찾습니다. `interrupt()` payload는 checkpoint에 남습니다.
    """
    decision = interrupt(
        {
            # **tool_call id를 그대로 쓰면 안 됩니다.** 같은 chat에서 지난 턴의 카드가
            # 늦게 눌렸을 때, id가 겹치면 **현재 대기가 그 승인으로 풀립니다** — 유저가
            # 지금 카드를 안 봤는데 쓰기 도구가 돕니다. 재개 때 이 값이 다시 계산되지만
            # `interrupt()`가 저장된 결정을 돌려줘서 payload는 무시됩니다.
            # server 승인 API path·공유 챗봇 조회에 공개 식별자로 노출돼서 13자 TSID로 발급합니다
            # (계약 `^[0-9A-HJKMNP-TV-Z]{13}$`). 13자가 아니면 server가 승인 row 등록을 건너뜁니다.
            "approvalId": tsid(),
            "toolCallId": str(call["id"]),
            # 계약 이름으로 되돌립니다. 모델은 밑줄 이름을 보지만 server·web은 점 이름을 압니다.
            "tool": contract_name(str(call["name"])),
            "summary": _summarize(call),
        }
    )
    return bool(decision == "APPROVED")


def _summarize(call: dict[str, Any]) -> str:
    """승인 카드에 뜨는 한 줄입니다. 인자를 통째로 보여주면 카드가 읽히지 않습니다."""
    args = call.get("args") or {}
    title = args.get("title") or args.get("term") or ""
    name = contract_name(str(call["name"]))
    return f"{name}: {title}" if title else name


def _tool_events(update: Any, seen: set[str]) -> Iterator[ChatTurnEvent]:
    """`updates`에서 도구 사건을 뽑습니다.

    `agent` 노드가 tool_call을 내면 `ToolStarted`, `tools` 노드가 `ToolMessage`를 돌려주면
    `ToolFinished`입니다. **`seen`으로 거르는 이유**는 `interrupt()` 재개 때 노드가 처음부터
    다시 실행돼서 같은 tool_call이 두 번 흘러오기 때문입니다.
    """
    if not isinstance(update, dict):
        return
    for node, payload in update.items():
        if not isinstance(payload, dict):
            continue
        for message in payload.get("messages", []) or []:
            for call in getattr(message, "tool_calls", []) or []:
                call_id = str(call.get("id"))
                if call_id in seen:
                    continue
                seen.add(call_id)
                yield ToolStarted(
                    tool_call_id=call_id,
                    tool=contract_name(str(call["name"])),
                    summary=_summarize(call),
                )
            if node == TOOLS_NODE and isinstance(message, ToolMessage):
                yield _finished(message)


def _clamped(message: Any) -> Any:
    """도구 결과를 그 도구의 상한까지 줄입니다.

    **한 곳에서 합니다.** 예전에는 `notes_read`만 자기 안에서 8000자로 잘랐고 나머지는
    무제한이었습니다. 도구가 늘 때마다 자르는 것을 기억해야 하면 언젠가 빠뜨립니다.

    **`artifact`도 같이 줄입니다.** `content`만 줄이면 `ToolResult.text`에 원문이 남고,
    그것도 checkpoint에 저장돼서 크기 상한이 실제로는 동작하지 않습니다.
    """
    if not isinstance(message, ToolMessage):
        return message
    content = str(message.content)
    shortened = clamp(str(message.name or ""), content)
    if shortened == content:
        return message
    result = ToolResult.of(message.artifact)
    return ToolMessage(
        content=shortened,
        tool_call_id=message.tool_call_id,
        name=message.name,
        artifact=replace(result, text=shortened) if result is not None else message.artifact,
        status=message.status,
    )


def _mark_failure(message: Any) -> Any:
    """도구가 알린 실패를 `ToolMessage.status`로 옮깁니다.

    **`ToolNode`는 예외를 잡았을 때만 status를 error로 둡니다.** 우리 도구는 실패를
    반환값으로 알리므로(예외로 올리면 턴이 죽습니다) 여기서 한 번 더 표시합니다.
    성패는 `artifact`에 있고 `content`는 모델이 읽을 문구뿐입니다.
    """
    if not isinstance(message, ToolMessage):
        return message
    result = ToolResult.of(message.artifact)
    if result is None or not result.failed:
        return message
    return ToolMessage(
        content=message.content,
        tool_call_id=message.tool_call_id,
        name=message.name,
        artifact=result,
        status="error",
    )


_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_ID_LABEL_PATTERN = re.compile(rf"\s*[·,]?\s*\S*id\s*[:=]\s*{_UUID}", re.IGNORECASE)
_UUID_PATTERN = re.compile(_UUID)


def _redact_ids(text: str) -> str:
    """SSE로 나가는 요약에서 UUID 형태의 내부 id를 지웁니다.

    `linear_list_teams`·`linear_list_projects`는 모델이 다음 도구 호출(`team_id` 등)에
    써야 해서 `ToolMessage.content`에는 id를 그대로 담습니다 — 여기서 건드리는 건 그 문자열이
    아니라 `_finished`가 SSE `summary`로 잘라내는 **복사본**입니다. spec의 성공 기준
    "UUID를 사용자에게 노출하지 않는다"를 요약 쪽에서만 지킵니다.

    `· id: <uuid>` 형태를 통째로 지우고, 그 라벨 없이 UUID만 박혀 있어도 한 번 더 지웁니다 —
    다음에 추가되는 조회 도구가 라벨을 안 붙여도 안전하도록 표준 UUID 형식 자체를 봅니다.
    이슈 identifier(`APP-1`)·URL은 이 형식이 아니라 그대로 남습니다.
    """
    return _UUID_PATTERN.sub("", _ID_LABEL_PATTERN.sub("", text))


def _finished(message: ToolMessage) -> ToolFinished:
    """도구가 실패해도 **스트림은 계속됩니다.** 401이 여기로 옵니다.

    `ToolNode`는 예외를 다시 던지므로, 여기 오는 실패는 도구가 반환값으로 알린 것뿐입니다.

    **`url`을 본문에서 찾지 않습니다.** 예전에는 `http`로 시작하는 첫 단어를 집었는데,
    조회 결과에 섞인 남의 링크가 "만든 리소스"로 나갔습니다. 이제 도구가 명시합니다.
    """
    result = ToolResult.of(message.artifact)
    failed = message.status == "error" or (result is not None and result.failed)
    return ToolFinished(
        tool_call_id=str(message.tool_call_id),
        status="error" if failed else "success",
        summary=_redact_ids(str(message.content))[:200],
        url=result.url if result is not None else None,
    )
