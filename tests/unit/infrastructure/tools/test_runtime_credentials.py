import warnings
from dataclasses import replace

import pytest
from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.infrastructure.agent.chatbot.branches.direct_tools import build_branch
from heymoa.infrastructure.agent.chatbot.graph_state import AgentState
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.result import ToolResult, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context


async def test_도구는_토큰을_받지만_입력_직렬화와_결과에는_남기지_않습니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    marker = "MARK7349"
    received: list[tuple[str, str, int]] = []

    @tool("probe_read", response_format="content_and_artifact")
    async def probe(
        label: str, repeat: int, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """지정한 문구를 요청한 횟수만큼 읽습니다."""
        received.append((runtime.context.token("probe"), label, repeat))
        return succeeded_with(label * repeat)

    async def duplicate() -> str:
        return "이미 읽었습니다."

    catalog = ToolCatalog((ToolSpec("probe.read", "probe", "read", "probe", lambda _: probe, 100),))
    graph = StateGraph(AgentState, context_schema=AgentContext, input_schema=AgentState)
    graph.add_node("tools", build_branch([probe], catalog, duplicate, duplicate).graph)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    compiled = graph.compile()
    ctx = replace(context(), credentials=ToolCredentialsDto({"probe": marker}))
    message = AIMessage(
        "",
        tool_calls=[{"name": "probe_read", "args": {"label": "확인", "repeat": 2}, "id": "p1"}],
    )
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        result = await compiled.ainvoke({"messages": [message]}, context=ctx)
    answers = [item for item in result["messages"] if isinstance(item, ToolMessage)]
    private_surface = "\n".join(str(warning.message) for warning in captured) + caplog.text
    exposed = marker in private_surface or marker in repr(result)
    delivered = received == [(marker, "확인", 2)]
    serialization_warning = "Pydantic serializer warnings" in private_surface
    assert (delivered, exposed, serialization_warning, [item.content for item in answers]) == (
        True,
        False,
        False,
        [fence("probe_read", "확인확인")],
    )
