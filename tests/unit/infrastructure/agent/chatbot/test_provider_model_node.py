"""provider의 모델 노드가 응답을 어떻게 받나.

Responses API로 옮기면서 응답 content가 문자열에서 블록 목록이 될 수 있습니다.
**이 노드가 깨지는 방식은 전부 조용합니다** — 흘릴 텍스트가 빈 문자열이 되거나
사용자에게 추론이 새거나입니다. 그래서 대본 응답으로 두 갈래를 짚습니다.
"""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import Runtime

from heymoa.application.dto.credentials import ToolCredentials
from heymoa.application.policies.chat import IntentSpec, ProviderSpec
from heymoa.application.policies.nodes import Effort
from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.providers.nodes.model import build_model_node
from heymoa.infrastructure.agent.chatbot.state import HANDOFF, PROVIDER_MESSAGES, TURN_CONTENT
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolCatalog, ToolDeps
from tests.factories.policies import transport

SPEC = ProviderSpec(
    model="openai/gpt-5",
    effort=Effort.MEDIUM,
    prompt="providers/linear",
    intents={"create_issue": IntentSpec(tools=("linear",))},
    max_steps=6,
)

REASONING = {"type": "reasoning", "summary": [], "id": "rs_1"}
"""Responses 응답에 섞여 오는 블록입니다. 사용자에게 나가면 안 됩니다."""


class _Model:
    """대본 하나를 돌려줍니다. `bind_tools`는 자기 자신을 돌려줍니다."""

    def __init__(self, response: Any) -> None:
        self._response = response

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_Model":
        return self

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return self._response


def _runtime() -> Runtime[AgentContext]:
    turn = ChatTurn(
        chat_id="c1",
        message="이슈 만들어 주세요",
        workspace_id="w1",
        note_ids=("n1",),
    )
    context = AgentContext(
        turn=turn,
        credentials=ToolCredentials(values={"linear": "token"}),
        # 이 노드는 조회 창구도 검색도 안 씁니다.
        sources=None,  # type: ignore[arg-type]
        metrics=TurnMetrics(feature=CHAT, run_key="chat-1"),
    )
    return Runtime(context=context)


async def _call(response: Any, runtime: Runtime[AgentContext] | None = None) -> Any:
    node = build_model_node(
        SPEC,
        _Model(response),  # type: ignore[arg-type]
        StaticPrompts({"providers/linear": "지시"}),
        ToolCatalog([]),
        ToolDeps(search=None, external=transport()),  # type: ignore[arg-type]
    )
    state = {
        HANDOFF: {"provider": "linear", "intent": "create_issue", "task": "이슈 생성"},
        PROVIDER_MESSAGES: [HumanMessage("이슈 생성")],
    }
    return await node(state, runtime or _runtime())


@pytest.mark.asyncio
async def test_AIMessage가_아니면_턴을_끊는다() -> None:
    """빈 답으로 넘어가면 사용자는 아무 말도 없이 끝난 턴을 봅니다."""
    with pytest.raises(TypeError):
        await _call("문자열 응답")


@pytest.mark.asyncio
async def test_계획_문장은_답변_본문에_안_쌓인다() -> None:
    """provider 의 계획 문장은 `ThinkingDelta` 로만 나갑니다.

    `TURN_CONTENT` 는 `message_end.content` 가 되고 server 가 그것을 히스토리로 저장합니다.
    여기에 계획 문장을 붙이면 **같은 문장이 접이식과 답변 본문에 두 벌** 서고, 마지막
    프레임에서 web 이 본문을 `content` 로 갈아끼울 때 답 전체가 다시 떠오릅니다.
    """
    response = AIMessage(
        content=[REASONING, {"type": "text", "text": "이슈를 만들겠습니다"}],
        tool_calls=[{"name": "linear_create_issue", "args": {}, "id": "t1"}],
    )
    assert TURN_CONTENT not in await _call(response)


@pytest.mark.asyncio
async def test_도구를_안_부르는_응답도_본문에_안_쌓인다() -> None:
    """마지막 답은 오케스트레이터가 다시 씁니다. 여기서 쌓으면 같은 말이 두 번 나갑니다."""
    response = AIMessage(content="다 만들었습니다")
    assert TURN_CONTENT not in await _call(response)


@pytest.mark.asyncio
async def test_provider가_도구를_부른_응답도_왕복으로_센다() -> None:
    """사용자가 기다린 왕복은 갈래를 안 가립니다. 여기서 안 세면 핸드오프 턴의 왕복이 0입니다."""
    runtime = _runtime()
    response = AIMessage(
        content="이슈를 만들겠습니다",
        tool_calls=[{"name": "linear_create_issue", "args": {}, "id": "t1"}],
    )

    await _call(response, runtime)

    assert runtime.context.metrics.tool_batches == 1


@pytest.mark.asyncio
async def test_provider의_한_응답에_호출이_둘이어도_왕복은_하나다() -> None:
    """왕복이 아니라 호출을 세면 병렬로 묶은 이득이 지표에서 사라집니다."""
    runtime = _runtime()
    response = AIMessage(
        content="",
        tool_calls=[
            {"name": "linear_create_issue", "args": {}, "id": "t1"},
            {"name": "linear_create_issue", "args": {"title": "둘"}, "id": "t2"},
        ],
    )

    await _call(response, runtime)

    assert runtime.context.metrics.tool_batches == 1


@pytest.mark.asyncio
async def test_provider의_마지막_정리_응답은_왕복이_아니다() -> None:
    """도구를 안 부른 응답은 루프를 끝내는 답입니다. 세면 없는 왕복이 하나 생깁니다."""
    runtime = _runtime()

    await _call(AIMessage(content="이슈를 만들었습니다"), runtime)

    assert runtime.context.metrics.tool_batches == 0


@pytest.mark.asyncio
async def test_provider의_게이트웨이_호출_id도_남는다() -> None:
    """핸드오프 턴이 낸 호출도 같은 실행의 비용입니다. 여기서 빠지면 그 몫이 안 잡힙니다."""
    runtime = _runtime()

    await _call(AIMessage(content="다 만들었습니다", id="gen-2"), runtime)

    assert runtime.context.metrics.provider_request_ids == ["gen-2"]
