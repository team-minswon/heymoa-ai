"""승인 노드의 재개: 결정과 함께 사람이 답한 카드의 id 를 호출별로 남깁니다."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from heymoa.infrastructure.agent.chatbot.graph_state import (
    APPROVAL_IDS,
    APPROVALS,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.agent.chatbot.providers.nodes.approval import build_approval_node
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.spec import ToolSpec

CONFIG: Any = {"configurable": {"thread_id": "t"}}


def _graph() -> Any:
    catalog = ToolCatalog(
        (
            ToolSpec(
                name="heymoa.update_task",
                bundle="heymoa.tasks",
                kind="write",
                credential=None,
                build=lambda deps: None,  # type: ignore[arg-type,return-value]
                max_chars=100,
            ),
        )
    )
    ids = iter(["0CARD00000001", "0AGAIN0000001"])
    builder = StateGraph(ProviderState)
    builder.add_node("approval", build_approval_node(catalog, new_id=lambda: next(ids)))
    builder.add_edge(START, "approval")
    builder.add_edge("approval", END)
    return builder.compile(checkpointer=InMemorySaver())


def _call() -> dict[str, Any]:
    message = AIMessage("", tool_calls=[{"id": "c1", "name": "heymoa_update_task", "args": {}}])
    return {PROVIDER_MESSAGES: [message]}


@pytest.mark.parametrize(
    ("resume", "ids"),
    [
        ({"decision": "APPROVED", "approval_id": "0CARD00000001"}, {"c1": "0CARD00000001"}),
        ("APPROVED", {}),
    ],
)
async def test_재개_값의_승인_id_를_호출별로_남긴다(resume: Any, ids: dict[str, str]) -> None:
    graph = _graph()
    await graph.ainvoke(_call(), CONFIG)

    state = await graph.ainvoke(Command(resume=resume), CONFIG)

    assert (state[APPROVALS], state[APPROVAL_IDS]) == ({"c1": "APPROVED"}, ids)
