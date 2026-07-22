"""채팅 그래프.

**노드가 하나입니다.** 도구가 없어서 루프도 없습니다 — 도구와 tools edge는 APP-108이 붙입니다.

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

import openai
from langchain_core.messages import (
    AIMessageChunk,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from heymoa_ai.application.errors import CONTEXT_UNAVAILABLE, INTERNAL, LLM_PROVIDER_ERROR
from heymoa_ai.domain.entities.chat import (
    ApprovalRequested,
    ApprovalResolved,
    ChatTurn,
    ChatTurnEvent,
    TextDelta,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.domain.ports.chat import ApprovalRegistry
from heymoa_ai.infrastructure.chat.approval import InProcessApprovalRegistry
from heymoa_ai.infrastructure.chat.profiles import PROFILES, select_profile
from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.registry import WRITE_TOOLS, tools_for
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["ChatContext", "ChatState", "LangGraphChatAgent"]

logger = logging.getLogger(__name__)

FEATURE = "chat"
"""Langfuse 프로젝트 하나에 분석과 채팅이 같이 쌓입니다. 이 값으로 갈라 봅니다."""

RUN_NAME = "chat-turn"

TOOLS_NODE = "tools"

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
        callbacks: list[Any] | None = None,
        deps: ChatDeps | None = None,
        approvals: ApprovalRegistry | None = None,
    ) -> None:
        self._model = model
        self._context = context_client
        self._callbacks = callbacks or []
        self._deps = deps
        self._approvals = approvals or InProcessApprovalRegistry()
        # checkpointer가 없으면 `interrupt()`가 아예 못 돕니다 — 상태를 저장할 곳이 없습니다.
        # 그래서 승인 확인도 건너뜁니다 (`aget_state`가 터집니다).
        self._can_interrupt = checkpointer is not None
        self._graph = self._build(checkpointer)

    async def stream(self, turn: ChatTurn) -> AsyncIterator[ChatTurnEvent]:
        """토큰을 흘리고 마지막에 전문을 한 번 더 냅니다.

        `stream_mode="messages"` 하나만 씁니다. `updates`를 같이 켜면 같은 텍스트가
        두 경로로 들어오고, 어긋날 때 어느 쪽이 맞는지 정할 근거가 없습니다.
        """
        message_id = uuid4().hex
        yield TurnStarted(chat_id=turn.chat_id, message_id=message_id)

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
            "callbacks": self._callbacks,
        }
        parts: list[str] = []
        context = ChatContext(turn=turn, excludes_current_note=profile.excludes_current_note)
        payload: Any = {"messages": [HumanMessage(turn.message)], "profile_key": profile.key}
        try:
            # **승인 때문에 루프입니다.** 쓰기 도구가 `interrupt()`를 부르면 astream이 조용히
            # 끝나므로, 승인을 받아 `Command(resume=…)`로 다시 돌립니다.
            while True:
                async for chunk, _meta in self._graph.astream(
                    payload, config=config, context=context, stream_mode="messages"
                ):
                    delta = _text_of(chunk)
                    if delta:
                        parts.append(delta)
                        yield TextDelta(delta=delta)

                if not self._can_interrupt:
                    break
                # `interrupt`는 `messages` 모드에 안 나옵니다 — 상태에서 꺼냅니다.
                # `updates`를 켜지 않는 이유는 APP-76 결정 그대로입니다.
                pending = (await self._graph.aget_state(config)).interrupts
                if not pending:
                    break
                request = dict(pending[0].value)
                yield ApprovalRequested(
                    approval_id=str(request["approvalId"]),
                    tool_call_id=str(request["toolCallId"]),
                    tool=str(request["tool"]),
                    summary=request.get("summary"),
                )
                decision = await self._approvals.wait(str(request["approvalId"]))
                yield ApprovalResolved(approval_id=str(request["approvalId"]), decision=decision)
                payload = Command(resume=decision)
        except GraphRecursionError:
            logger.warning("도구 루프가 한계를 넘었습니다: chat_id=%s", turn.chat_id)
            yield TurnFailed(code=INTERNAL, message="자료를 너무 많이 찾다가 멈췄습니다")
            return
        except ContextUnavailableError as exc:
            logger.warning("컨텍스트를 못 가져왔습니다: chat_id=%s %s", turn.chat_id, exc)
            yield TurnFailed(
                code=CONTEXT_UNAVAILABLE, message="회의 컨텍스트를 가져오지 못했습니다"
            )
            return
        except Exception as exc:
            # 예외 원문을 `message`에 넣지 않습니다. 계약이 "UI 표시 가능한 사유"라고 정했는데
            # `the connection is closed` 같은 영문이 그대로 유저 화면에 뜹니다. 원문은 로그에만.
            logger.exception("채팅 턴이 실패했습니다: chat_id=%s", turn.chat_id)
            llm_failed = isinstance(exc, openai.OpenAIError)
            yield TurnFailed(
                code=LLM_PROVIDER_ERROR if llm_failed else INTERNAL,
                message="답변을 만들지 못했습니다" if llm_failed else "일시적인 오류가 났습니다",
            )
            return

        yield TurnFinished(message_id=message_id, content="".join(parts))

    def _build(self, checkpointer: BaseCheckpointSaver[Any] | None) -> Any:
        graph = StateGraph(ChatState, context_schema=ChatContext)
        graph.add_node("agent", self._agent)
        graph.add_node(TOOLS_NODE, self._tools)
        graph.add_edge(START, "agent")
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
        return tools_for(self._deps, turn.credentials)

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
            messages.extend(result.get("messages", []))
        return {"messages": messages}

    async def _agent(self, state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, Any]:
        """조립한 컨텍스트는 **로컬 변수로만 존재합니다.** 반환값만 checkpoint에 남습니다."""
        turn = runtime.context.turn
        profile = PROFILES[state["profile_key"]]
        prefix = await profile.context.assemble(self._context, turn)
        system = CachedPrompt(prefix=prefix, instruction=profile.instruction).render()
        model = self._model
        # **연동 안 된 도구는 모델에게 아예 안 보입니다.** 없는 도구를 부르고 실패하는 것보다
        # 낫습니다. `note` profile은 그 노트를 통째로 갖고 있어서 도구가 없습니다.
        # 같은 집합을 `_tools`가 실행에서도 씁니다 — 둘이 갈라지면 게이트가 뚫립니다.
        if bound := self._allowed(state, turn):
            model = self._model.bind_tools(bound)
        reply = await model.ainvoke([SystemMessage(system), *state["messages"]])
        return {"messages": [reply]}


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
            "approvalId": f"{call['id']}",
            "toolCallId": str(call["id"]),
            "tool": str(call["name"]),
            "summary": _summarize(call),
        }
    )
    return bool(decision == "APPROVED")


def _summarize(call: dict[str, Any]) -> str:
    """승인 카드에 뜨는 한 줄입니다. 인자를 통째로 보여주면 카드가 읽히지 않습니다."""
    args = call.get("args") or {}
    title = args.get("title") or args.get("term") or ""
    return f"{call['name']}: {title}" if title else str(call["name"])
