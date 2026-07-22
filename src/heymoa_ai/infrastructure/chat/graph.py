"""채팅 그래프.

**노드가 하나입니다.** 도구가 없어서 루프도 없습니다 — 도구와 tools edge는 APP-108이 붙입니다.

이 파일의 급소는 **무엇이 checkpoint에 남는가**입니다. `AsyncPostgresSaver`가 state를
통째로 DB에 쓰기 때문에, 전사가 state에 들어가면 회의 녹취가 턴마다 중복 적재되고
크리덴셜이 들어가면 비밀이 영속화됩니다. 그래서 둘 다 노드 안 로컬 변수와
`runtime.context`로만 삽니다 — 컨텍스트 조립을 별도 노드로 빼지 않는 이유가 이것입니다.
"""

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any, TypedDict
from uuid import uuid4

import openai
from langchain_core.messages import AIMessageChunk, AnyMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime

from heymoa_ai.application.errors import CONTEXT_UNAVAILABLE, INTERNAL, LLM_PROVIDER_ERROR
from heymoa_ai.domain.entities.chat import (
    ChatTurn,
    ChatTurnEvent,
    TextDelta,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.domain.errors import ContextUnavailableError
from heymoa_ai.infrastructure.chat.profiles import PROFILES, select_profile
from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.registry import tools_for
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps
from heymoa_ai.infrastructure.heymoa_server.context_client import HttpContextClient
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["ChatContext", "ChatState", "LangGraphChatAgent"]

logger = logging.getLogger(__name__)

FEATURE = "chat"
"""Langfuse 프로젝트 하나에 분석과 채팅이 같이 쌓입니다. 이 값으로 갈라 봅니다."""

RUN_NAME = "chat-turn"

TOOLS_NODE = "tools"

_ALL_CREDENTIALS: dict[str, str] = {}
"""`ToolNode`에 달 도구를 고를 때 쓰는 빈 자격 목록입니다.

지금은 `credential`이 있는 도구가 없어서 전부 통과합니다. APP-79에서 외부 도구가 들어오면
**실행 노드에는 전부 달되 바인딩만 걸러야** 합니다 — 모델이 못 보는 도구는 애초에 못 부릅니다.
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
    ) -> None:
        self._model = model
        self._context = context_client
        self._callbacks = callbacks or []
        self._deps = deps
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
        try:
            async for chunk, _meta in self._graph.astream(
                {"messages": [HumanMessage(turn.message)], "profile_key": profile.key},
                config=config,
                context=ChatContext(turn=turn),
                stream_mode="messages",
            ):
                delta = _text_of(chunk)
                if delta:
                    parts.append(delta)
                    yield TextDelta(delta=delta)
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
        # ToolNode에는 **모든** 도구를 답니다. 무엇을 모델에게 보일지는 `bind_tools`가 정하고,
        # 여기는 모델이 이미 부르기로 한 것을 실행하기만 합니다.
        graph.add_node(TOOLS_NODE, ToolNode(self._all_tools()))
        graph.add_edge(START, "agent")
        graph.add_conditional_edges("agent", _route, {TOOLS_NODE: TOOLS_NODE, END: END})
        graph.add_edge(TOOLS_NODE, "agent")
        return graph.compile(checkpointer=checkpointer)

    def _all_tools(self) -> list[Any]:
        return [] if self._deps is None else tools_for(self._deps, _ALL_CREDENTIALS)

    async def _agent(self, state: ChatState, runtime: Runtime[ChatContext]) -> dict[str, Any]:
        """조립한 컨텍스트는 **로컬 변수로만 존재합니다.** 반환값만 checkpoint에 남습니다."""
        turn = runtime.context.turn
        profile = PROFILES[state["profile_key"]]
        prefix = await profile.context.assemble(self._context, turn)
        system = CachedPrompt(prefix=prefix, instruction=profile.instruction).render()
        model = self._model
        # **연동 안 된 도구는 모델에게 아예 안 보입니다.** 없는 도구를 부르고 실패하는 것보다
        # 낫습니다. `note` profile은 그 노트를 통째로 갖고 있어서 도구가 없습니다.
        if profile.tools and self._deps is not None:
            if bound := tools_for(self._deps, turn.credentials):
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
