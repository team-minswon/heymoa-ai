"""회의 연결 읽기는 공유하고 원문 탐색은 해당 역할에만 붙입니다."""

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.explorers.tools import NOT_BOUND
from heymoa.infrastructure.server.agent_api import AgentApi
from tests.doubles.chat_models import ScriptedModel
from tests.unit.infrastructure.agent.chatbot.test_explorer_hops import _graph_runner
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    POLICIES,
    _call,
    _orchestrator,
    _report,
    _turn,
)
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT
from tests.unit.infrastructure.tools.test_meeting_query_reads import _links


@pytest.mark.parametrize("role", ["root", "meetings", "workspace"])
async def test_역할마다_회의_연결은_읽고_업무_탐색기는_전사_도구를_실행하지_않는다(
    role: str,
) -> None:
    name = "workspace_meeting_outgoing_links"
    link_call = AIMessage(
        "", tool_calls=[_call(name, {"project": PROJECT, "source_note": "N1"}, "links")]
    )
    calls = [link_call]
    if role == "workspace":
        calls.insert(
            0,
            AIMessage("", tool_calls=[_call("workspace_note_transcript", {"note": "N1"}, "raw")]),
        )
    subject = ScriptedModel(
        replies=[
            *calls,
            AIMessage("일정이 바뀌었습니다.")
            if role == "root"
            else _report(target="workspace", refs=["N1"]),
        ]
    )
    models = {"chat/base": subject}
    if role != "root":
        models = {
            "chat/base": _orchestrator(
                _call(f"{role}_explore", {"question": "변경 확인", "goal": "변경 확인"}, "delegate")
            ),
            f"explorers/{role}": subject,
        }
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": _links(), "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        await _turn(
            _graph_runner(models, POLICIES, AgentApi(client, "token", None)), note_ids=(NOTE,)
        )
    answers = [
        message
        for prompt in subject.prompts
        for message in prompt
        if isinstance(message, ToolMessage)
    ]
    assert len(seen) == 1
    linked = next(message for message in answers if message.name == name)
    assert (seen[0].url.path, linked.status) == (
        f"/internal/v2/projects/{PROJECT}/query/meetings/{NOTE}/links",
        "success",
    )
    assert "일정을 바꿨습니다" in linked.content
    if role == "workspace":
        assert any(
            NOT_BOUND in str(message.content)
            for message in answers
            if message.name == "workspace_note_transcript"
        )
    else:
        assert "workspace_note_transcript" in subject.bindings[0]["tools"]
