"""회의 페이지의 재시도·방향·실패를 실제 읽기 경로에서 확인합니다."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.infrastructure.agent.chatbot.graph_state import PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.result import ToolResult
from heymoa.infrastructure.turn_context import AgentContext
from tests.factories.chat import context
from tests.factories.policies import RENDERING, tool_deps
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT, _read
from tests.unit.infrastructure.tools.test_meeting_query_reads import AT, OTHER, REQUEST, _links


def _meetings() -> dict[str, Any]:
    return {"meetings": [], "hasMore": False, "nextStartedAt": None, "nextNoteId": None}


def _end_links() -> dict[str, Any]:
    return _links() | {
        "hasMore": False,
        "nextLinkIndex": None,
        "stopReason": "EXHAUSTED",
    }


async def test_요청한_출발_회의와_다른_응답을_그_회의의_연결로_전달하지_않는다() -> None:
    seen, result = await _read(
        "workspace_meeting_outgoing_links",
        {"project": "P1", "source_note": "N1"},
        _links() | {"sourceNoteId": OTHER},
    )
    assert (len(seen), result.failed, result.found) == (1, True, None)


@pytest.mark.parametrize("outgoing", [False, True])
@pytest.mark.parametrize("cursor", [123, "123", "2026-10-18T01:02:03"])
async def test_그대로_재사용할_수_없는_시각_커서를_정상으로_내보내지_않는다(
    outgoing: bool,
    cursor: str | int,
) -> None:
    name = "workspace_meeting_outgoing_links" if outgoing else "workspace_project_meetings"
    args = {"project": "P1", **({"source_note": "N1"} if outgoing else {})}
    page = (
        _links()
        | {
            "requestId": None,
            "phase": "RELATIONS",
            "nextLinkIndex": None,
            "nextBeforeCreatedAt": cursor,
            "nextBeforeRequestId": REQUEST,
            "meetingLinks": [],
            "agendaLinks": [],
            "stopReason": "QUERY_LIMIT",
        }
        if outgoing
        else _meetings() | {"hasMore": True, "nextStartedAt": cursor, "nextNoteId": OTHER}
    )
    seen, result = await _read(name, args, page)
    assert (len(seen), result.failed, result.found) == (1, True, None)


async def _execute(name: str, args: dict[str, Any], handler: Any) -> ToolResult:
    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handler)
    ) as client:
        api = AgentApi(client, None)
        tools = [
            spec.build(tool_deps(heymoa=api))
            for spec in tool_specs(RENDERING)
            if spec.model_name == name
        ]
        builder = StateGraph(ProviderState, context_schema=AgentContext)
        builder.add_node("tools", ToolNode(tools, messages_key=PROVIDER_MESSAGES))
        builder.add_edge(START, "tools")
        ctx = context()
        ctx.references.notes.label_of(NOTE)
        ctx.references.projects.label_of(PROJECT)
        out = await builder.compile().ainvoke(
            {
                PROVIDER_MESSAGES: [
                    AIMessage("", tool_calls=[{"name": name, "id": "m1", "args": args}])
                ]
            },
            context=ctx,
        )
        result = ToolResult.from_artifact(out[PROVIDER_MESSAGES][-1].artifact)
        assert result is not None
        return result


async def test_빈_목록_검사창의_두_위치를_그대로_다음_조회와_재시도에_쓴다() -> None:
    at = "2026-10-18T01:02:03.123456789+09:00"
    page = _meetings() | {"hasMore": True, "nextStartedAt": at, "nextNoteId": OTHER}
    first, result = await _read("workspace_project_meetings", {"project": "P1"}, page)
    raw = json.loads(result.text)
    args = {
        "project": "P1",
        "after_started_at": raw["nextStartedAt"],
        "after_note_id": raw["nextNoteId"],
    }
    second, end = await _read("workspace_project_meetings", args, _meetings())
    retry, repeated = await _read("workspace_project_meetings", args, _meetings())

    assert (
        len(first),
        result.failed,
        result.found,
        raw["hasMore"],
        dict(second[0].url.params),
        str(second[0].url),
        end.text,
    ) == (
        1,
        False,
        0,
        True,
        {"afterStartedAt": at, "afterNoteId": OTHER},
        str(retry[0].url),
        repeated.text,
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"hasMore": True},
        {"nextNoteId": OTHER},
        {"nextStartedAt": AT, "nextNoteId": OTHER},
        {"hasMore": "false"},
        {"meetings": [{"noteId": OTHER, "startedAt": AT}]},
    ],
)
async def test_목록의_누락이나_모순을_확인된_영건으로_숨기지_않는다(
    changes: dict[str, Any],
) -> None:
    seen, result = await _read(
        "workspace_project_meetings", {"project": "P1"}, _meetings() | changes
    )
    assert (len(seen), result.failed, result.found) == (1, True, None)


async def test_같은_연결_위치_0의_재시도는_원본_판과_근거를_바꾸거나_소비하지_않는다() -> None:
    args = {"project": "P1", "source_note": "N1", "request_id": REQUEST, "after_link_index": 0}
    first, result = await _read("workspace_meeting_outgoing_links", args, _end_links())
    retry, repeated = await _read("workspace_meeting_outgoing_links", args, _end_links())
    raw = json.loads(result.text)

    assert (
        len(first),
        len(retry),
        str(first[0].url),
        result.text,
        raw["meetingLinks"][0]["link"]["source"]["revision"],
        raw["meetingLinks"][0]["link"]["evidenceSequences"],
        result.found,
    ) == (1, 1, str(retry[0].url), repeated.text, 3, [4, 9], 2)


async def test_한_회의의_outgoing_영건은_다른_회의에서_들어오는_연결을_포함하지_않는다() -> None:
    empty = _end_links() | {"meetingLinks": [], "agendaLinks": [], "inspectedLinks": 0}
    before, none = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": "N1"}, empty
    )
    outgoing = _end_links()
    outgoing["sourceNoteId"] = OTHER
    for kind in ("meetingLinks", "agendaLinks"):
        outgoing[kind][0]["link"]["source"]["noteId"] = OTHER
        outgoing[kind][0]["link"]["target"]["noteId"] = NOTE
    after, linked = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": OTHER}, outgoing
    )
    raw = json.loads(linked.text)

    assert (
        before[0].url.path,
        none.found,
        after[0].url.path,
        linked.found,
        raw["sourceNoteId"],
        raw["meetingLinks"][0]["link"]["target"]["noteId"],
    ) == (
        f"/internal/v2/projects/{PROJECT}/query/meetings/{NOTE}/links",
        0,
        f"/internal/v2/projects/{PROJECT}/query/meetings/{OTHER}/links",
        2,
        OTHER,
        NOTE,
    )


@pytest.mark.parametrize("status", [403, 409, 503])
async def test_회의_목록_실패_뒤_다른_전체_조회로_우회하지_않는다(status: int) -> None:
    seen, result = await _read(
        "workspace_project_meetings",
        {"project": "P1"},
        response=httpx.Response(
            status, json={"success": False, "error": {"code": "QUERY_FAILURE"}}
        ),
    )
    assert (len(seen), result.failed, result.found) == (1, True, None)


@pytest.mark.parametrize("outgoing", [False, True])
async def test_회의_HTTP_취소를_실제_요청까지_전파하고_후속_조회하지_않는다(outgoing: bool) -> None:
    entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    seen = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": _end_links() if outgoing else _meetings(),
                "error": None,
            },
        )

    name = "workspace_meeting_outgoing_links" if outgoing else "workspace_project_meetings"
    args = {"project": "P1", **({"source_note": "N1"} if outgoing else {})}
    pending = asyncio.create_task(_execute(name, args, handle))
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        assert (len(seen), cancelled.is_set()) == (1, True)
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
