"""회의 연결 읽기는 공유하고 원문 탐색은 해당 역할에만 붙입니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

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
from tests.unit.infrastructure.tools.test_meeting_query_reads import AT, OTHER, _links

RAW_ARGS: dict[str, dict[str, Any]] = {
    "workspace_note_agendas": {"note": "N1"},
    "workspace_note_agenda": {"note": "N1", "agenda_id": "0AGENDA000001"},
    "workspace_note_proposals": {"note": "N1"},
    "workspace_note_proposal": {"note": "N1", "proposal": "0PR0P0SA10001"},
    "workspace_note_transcript": {"note": "N1"},
    "workspace_proposal_relations": {"note": "N1", "proposals": ["0PR0P0SA10001"]},
}


@pytest.mark.parametrize(
    "role,delegation,raw_name",
    [
        ("root", True, "workspace_note_transcript"),
        ("root", False, "workspace_note_transcript"),
        ("meetings", True, "workspace_note_transcript"),
        *[("workspace", True, name) for name in RAW_ARGS],
    ],
)
async def test_역할별_원문_경계를_지키고_회의_목록과_연결은_직접_읽는다(
    role: str,
    delegation: bool,
    raw_name: str,
) -> None:
    calls = [
        AIMessage("", tool_calls=[_call(raw_name, RAW_ARGS[raw_name], "raw")]),
        AIMessage(
            "", tool_calls=[_call("workspace_project_meetings", {"project": PROJECT}, "list")]
        ),
        AIMessage(
            "",
            tool_calls=[
                _call(
                    "workspace_meeting_outgoing_links",
                    {"project": PROJECT, "source_note": "N1"},
                    "links",
                )
            ],
        ),
    ]
    subject = ScriptedModel(
        replies=[
            *calls,
            AIMessage("일정이 바뀌었습니다.")
            if role == "root"
            else _report(target="workspace", refs=["N1"]),
        ]
    )
    models = {"chat/base": subject, "chat/scoped": subject}
    if role != "root":
        models = {
            "chat/base": _orchestrator(
                _call(f"{role}_explore", {"question": "변경 확인", "goal": "변경 확인"}, "delegate")
            ),
            f"explorers/{role}": subject,
        }
    policies = replace(
        POLICIES,
        chat=POLICIES.chat.model_copy(
            update={
                "delegation": POLICIES.chat.delegation.model_copy(update={"enabled": delegation}),
            }
        ),
    )
    seen: list[httpx.Request] = []
    meeting_path = f"/internal/v2/projects/{PROJECT}/query/meetings"
    transcript_path = f"/internal/v2/notes/{NOTE}/query/transcript"

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == transcript_path:
            data = {
                "segments": [{"sequence": 7, "text": "원문 발언"}],
                "hasMore": False,
                "nextAfterSequence": None,
                "throughSequence": 7,
                "meetingEnded": True,
            }
        elif request.url.path == meeting_path:
            data = {
                "meetings": [{"noteId": OTHER, "title": "앞 회의", "startedAt": AT}],
                "hasMore": False,
                "nextStartedAt": None,
                "nextNoteId": None,
            }
        elif request.url.path == f"{meeting_path}/{NOTE}/links":
            data = _links()
        else:
            return httpx.Response(
                403, json={"success": False, "data": None, "error": {"code": "AGENT_SCOPE_DENIED"}}
            )
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        await _turn(
            _graph_runner(models, policies, AgentApi(client, "token", None)), note_ids=(NOTE,)
        )
    answers = {
        message.tool_call_id: message
        for message in subject.prompts[-1]
        if isinstance(message, ToolMessage)
    }
    bound_raw = set(subject.bindings[0]["tools"]) & RAW_ARGS.keys()
    assert (
        bound_raw,
        [request.url.path for request in seen],
        answers["raw"].status,
        answers["list"].status,
        answers["links"].status,
        "원문 발언" in str(answers["raw"].content),
        "앞 회의" in str(answers["list"].content),
        "일정을 바꿨습니다" in str(answers["links"].content),
    ) == (
        set() if role == "workspace" else set(RAW_ARGS),
        ([] if role == "workspace" else [transcript_path])
        + [meeting_path, f"{meeting_path}/{NOTE}/links"],
        "error" if role == "workspace" else "success",
        "success",
        "success",
        role != "workspace",
        True,
        True,
    )
