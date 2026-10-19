"""지도와 요약 도구가 전사 없이 저장 요약을 읽는 경로입니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.agent.chatbot.context.retrievers.turn_map import TurnMap
from heymoa.infrastructure.agent.chatbot.state import AgentState
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.tools.notes import build_meeting_summary
from tests.factories.chat import NOTE_ID, context, turn, turn_reads
from tests.factories.policies import RENDERING

SUMMARY: dict[str, Any] = {
    "status": "SUCCEEDED",
    "headline": {"text": "금요일에 배포합니다", "topics": [1]},
    "lead": [{"text": "진행 전 오류를 수정합니다", "topics": [1]}],
    "agendas": [
        {
            "title": "배포 일정",
            "summary": "금요일 배포로 확정합니다",
            "description": [{"text": "로그인 오류가 남았습니다", "itemIds": ["d1"]}],
            "sentences": [],
            "conclusions": [{"text": "민수 님이 로그인 오류를 수정합니다", "itemIds": ["d2"]}],
            "openItems": [{"text": "검수 일시는 미정입니다", "itemIds": ["d3"]}],
        }
    ],
}


def _source(
    data: dict[str, Any], seen: list[httpx.Request], *, status: int = 200
) -> HttpContextSource:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/meeting-review/summary"):
            body = data
        elif request.url.path.endswith("/notes"):
            body = {
                "notes": [
                    {
                        "noteId": NOTE_ID,
                        "title": "출시 회의",
                        "meetingStatus": "ENDED",
                        "hasAnalysis": True,
                    }
                ]
            }
        else:
            raise AssertionError(f"요약에 전체 context를 요청했습니다: {request.url.path}")
        return httpx.Response(status, json={"success": True, "data": body, "error": None})

    return HttpContextSource(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handle)),
        "token",
        None,
    )


async def test_지도와_요약_도구는_전사없이_같은_턴의_저장요약을_한번_읽는다() -> None:
    seen: list[httpx.Request] = []
    source = _source(SUMMARY, seen)
    scoped = TurnScopedContext(source, turn_reads())
    chat_turn = replace(turn(note_ids=(NOTE_ID,)), requested_by_user_id="user", turn_id="turn")
    runtime = replace(context(), turn=chat_turn, sources=scoped)
    sections = await TurnMap(RENDERING, None).build_sections(runtime)
    graph = StateGraph(AgentState, context_schema=AgentContext)
    graph.add_node("read", ToolNode([build_meeting_summary(RENDERING)]))
    graph.add_edge(START, "read")
    result = await graph.compile().ainvoke(
        {
            "messages": [
                AIMessage(
                    "", tool_calls=[{"name": "meeting_summary", "id": "c1", "args": {"note": "N1"}}]
                )
            ]
        },
        context=runtime,
    )
    text = result["messages"][-1].content
    await scoped.aclose()

    assert (
        [request.url.path for request in seen],
        dict(seen[-1].url.params),
        seen[-1].headers[INTERNAL_TOKEN_HEADER],
        "금요일에 배포" in sections["scope"],
        all(
            value in text
            for value in ("로그인 오류가 남았습니다", "민수 님이 로그인 오류", "검수 일시는 미정")
        ),
    ) == (
        [
            f"/internal/v1/workspaces/{chat_turn.workspace_id}/notes",
            f"/internal/v1/notes/{NOTE_ID}/meeting-review/summary",
        ],
        {"requestedBy": "user", "turnId": "turn"},
        "token",
        True,
        True,
    )


async def test_다음_턴은_요약을_다시_읽는다() -> None:
    seen: list[httpx.Request] = []
    data = SUMMARY.copy()
    source = _source(data, seen)
    observed = []
    for headline in ("첫 요약", "수정된 요약"):
        data["headline"] = {"text": headline}
        scoped = TurnScopedContext(source, turn_reads())
        summary = await scoped.read_summary(NOTE_ID, turn())
        assert summary is not None
        observed.append(summary.overview.splitlines()[0])
        await scoped.read_summary(NOTE_ID, turn())
        await scoped.aclose()

    assert (len(seen), observed) == (2, ["첫 요약", "수정된 요약"])


@pytest.mark.parametrize("status", ["FAILED", "INVALID"])
async def test_요약_실패나_계약오류를_요약_부재로_숨기지_않는다(status: str) -> None:
    with pytest.raises(ContextUnavailableError):
        await _source(SUMMARY | {"status": status}, []).read_summary(NOTE_ID, turn())


async def test_저장요약_부재는_전사를_대신_읽지_않고_없음으로_반환한다() -> None:
    seen: list[httpx.Request] = []
    summary = await _source(
        {"status": "NOT_AVAILABLE", "headline": None, "lead": [], "agendas": []}, seen
    ).read_summary(NOTE_ID, turn())

    assert (summary, len(seen), seen[0].url.path) == (
        None,
        1,
        f"/internal/v1/notes/{NOTE_ID}/meeting-review/summary",
    )


@pytest.mark.parametrize("status", [403, 503])
async def test_요약_HTTP_실패는_전체_전사나_요약_없음으로_대체하지_않는다(status: int) -> None:
    seen: list[httpx.Request] = []
    with pytest.raises(ContextUnavailableError):
        await _source(SUMMARY, seen, status=status).read_summary(NOTE_ID, turn())

    assert [request.url.path for request in seen] == [
        f"/internal/v1/notes/{NOTE_ID}/meeting-review/summary"
    ]


async def test_정본_문자열과_이전_문장형_안건_설명을_그대로_싣는다() -> None:
    data = {
        "status": "SUCCEEDED",
        "headline": {"text": "  배포 <금요일> & 다음 주\t"},
        "lead": [{"text": "첫 줄\n둘째 줄"}],
        "agendas": [
            {
                "title": "안건 원문",
                "summary": None,
                "description": [],
                "sentences": [{"text": "저장된 옛 설명"}],
                "conclusions": [{"text": "확정 원문"}],
                "openItems": [{"text": "미정 원문"}],
            }
        ],
    }
    summary = await _source(data, []).read_summary(NOTE_ID, turn())

    assert summary is not None and summary.overview == (
        "  배포 <금요일> & 다음 주\t\n첫 줄\n둘째 줄\n### 안건 원문\n"
        "저장된 옛 설명\n결론: 확정 원문\n남은 일: 미정 원문"
    )
