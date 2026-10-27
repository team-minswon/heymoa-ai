"""영어 승인 카드의 지문이 실제 쓰기와 결과 안내까지 이어지는지 확인합니다."""

from typing import Any, cast

import httpx
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.infrastructure.agent.chatbot.state import (
    APPROVAL_IDS,
    BEFORES,
    NAMES,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import context
from tests.factories.policies import RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_card_languages import ENGLISH


async def test_영어_카드의_승인은_쓰기를_보내고_영어_결과를_냅니다() -> None:
    posted: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(request)
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {"data": {}, "target": {"kind": "TASK", "id": "0TASK00000001"}},
                "error": None,
            },
        )

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(respond)
    ) as client:
        deps = tool_deps(heymoa=AgentApi(client, "test-token", None), phrases=ENGLISH)
        spec = next(spec for spec in tool_specs(RENDERING) if spec.name == "heymoa_create_task")
        args = {"project_id": "0PR0JECT00001", "content": "Write report"}
        assert spec.names is not None
        names = await spec.names(args, None, deps, context())
        graph = StateGraph(ProviderState)
        graph.add_node("tools", ToolNode([spec.build(deps)], messages_key=PROVIDER_MESSAGES))
        graph.add_edge(START, "tools")
        state = {
            PROVIDER_MESSAGES: [
                AIMessage("", tool_calls=[{"id": "c", "name": "heymoa_create_task", "args": args}])
            ],
            APPROVAL_IDS: {"c": "0APPR0VAL0001"},
            BEFORES: {"c": None},
            NAMES: {"c": names},
        }
        output = await cast(Any, graph.compile()).ainvoke(state, context=context())
        result = ToolResult.from_artifact(output[PROVIDER_MESSAGES][-1].artifact)
    assert (len(posted), result.outcome if result is not None else None) == (
        1,
        "‘Write report’ Task created.",
    )
