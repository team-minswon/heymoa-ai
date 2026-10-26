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
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.context_source import HttpContextSource
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import NOTE_ID, context, turn, turn_reads
from tests.factories.policies import PHRASES, RENDERING, tool_deps

POLICIES = load_policies()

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
        code = status if request.url.path.endswith("/meeting-review/summary") else 200
        return httpx.Response(code, json={"success": True, "data": body, "error": None})

    return HttpContextSource(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handle)),
        "token",
        None,
    )


async def _read(
    runtime: AgentContext, bundles: tuple[str, ...] = ("meeting.summary",), note: str = "N1"
) -> ToolResult:
    graph = StateGraph(AgentState, context_schema=AgentContext)
    graph.add_node("read", ToolNode(default_catalog(RENDERING).build_tools(bundles, tool_deps())))
    graph.add_edge(START, "read")
    result = await graph.compile().ainvoke(
        {
            "messages": [
                AIMessage(
                    "", tool_calls=[{"name": "meeting_summary", "id": "c1", "args": {"note": note}}]
                )
            ]
        },
        context=runtime,
    )
    artifact = ToolResult.from_artifact(result["messages"][-1].artifact)
    assert artifact is not None
    return artifact


@pytest.mark.parametrize("role", ["root", "meetings", "workspace", "heymoa"])
async def test_지도와_요약_도구는_전사없이_같은_턴의_저장요약을_한번_읽는다(role: str) -> None:
    seen: list[httpx.Request] = []
    source = _source(SUMMARY, seen)
    scoped = TurnScopedContext(source, turn_reads())
    chat_turn = replace(turn(note_ids=(NOTE_ID,)), requested_by_user_id="user", turn_id="turn")
    runtime = replace(context(), turn=chat_turn, sources=scoped)
    sections = await TurnMap(RENDERING, None, PHRASES).build_sections(runtime)
    profile = POLICIES.chat.select_profile(chat_turn)
    bundles = {
        "root": profile.direct_tools(),
        "meetings": profile.explorers["meetings"].tools,
        "workspace": profile.explorers["workspace"].tools,
        "heymoa": profile.providers["heymoa"].intents["notes"].tools,
    }[role]
    text = (await _read(runtime, bundles)).text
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


@pytest.mark.parametrize(
    ("data", "status", "expected_failed", "expected_text"),
    [
        (SUMMARY | {"status": "NOT_AVAILABLE"}, 200, False, "저장된 요약이 아직 없습니다."),
        (SUMMARY | {"status": "FAILED"}, 200, True, "읽기 실패"),
        (SUMMARY, 503, True, "읽기 실패"),
        (SUMMARY, 403, True, "읽기 실패"),
    ],
)
async def test_초기_지도에서_확인한_요약_부재와_실패를_다시_HTTP로_묻지_않는다(
    data: dict[str, Any], status: int, expected_failed: bool, expected_text: str
) -> None:
    seen: list[httpx.Request] = []
    scoped = TurnScopedContext(_source(data, seen, status=status), turn_reads())
    runtime = replace(context(), turn=turn(note_ids=(NOTE_ID,)), sources=scoped)
    await TurnMap(RENDERING, None, PHRASES).build_sections(runtime)
    message = await _read(runtime, POLICIES.chat.select_profile(runtime.turn).direct_tools())
    await scoped.aclose()

    assert (
        [request.url.path for request in seen],
        message.failed,
        expected_text in message.text,
    ) == (
        [
            f"/internal/v1/workspaces/{runtime.turn.workspace_id}/notes",
            f"/internal/v1/notes/{NOTE_ID}/meeting-review/summary",
        ],
        expected_failed,
        True,
    )


@pytest.mark.parametrize("note_id", ["0N0TE00000001", "0000000000001"])
async def test_알고있는_회의_ID는_목록이나_전사_조회없이_요약을_직접_읽는다(note_id: str) -> None:
    seen: list[httpx.Request] = []
    runtime = replace(context(), sources=_source(SUMMARY, seen))
    runtime.references.notes.label_of("0000000000002")
    message = await _read(runtime, note=note_id)

    assert (
        [request.url.path for request in seen],
        message.failed,
        "금요일에 배포" in message.text,
    ) == ([f"/internal/v1/notes/{note_id}/meeting-review/summary"], False, True)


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


@pytest.mark.parametrize(
    ("description", "legacy_fields", "expected_description"),
    [
        ([], {"sentences": [{"text": "저장된 옛 설명"}]}, "저장된 옛 설명"),
        ([{"text": "설명 전문 첫 줄\n둘째 줄"}], {}, "설명 전문 첫 줄\n둘째 줄"),
    ],
)
async def test_정본_문자열과_신구_안건_설명을_그대로_싣는다(
    description: list[dict[str, str]],
    legacy_fields: dict[str, Any],
    expected_description: str,
) -> None:
    data = {
        "status": "SUCCEEDED",
        "headline": {"text": "  배포 <금요일> & 다음 주\t"},
        "lead": [{"text": "첫 줄\n둘째 줄"}],
        "agendas": [
            {
                "title": "안건 원문",
                "summary": None,
                "description": description,
                **legacy_fields,
                "conclusions": [{"text": "확정 원문"}],
                "openItems": [{"text": "미정 원문"}],
            }
        ],
    }
    summary = await _source(data, []).read_summary(NOTE_ID, turn())

    assert summary is not None and summary.overview == (
        "  배포 <금요일> & 다음 주\t\n첫 줄\n둘째 줄\n### 안건 원문\n"
        f"{expected_description}\n결론: 확정 원문\n남은 일: 미정 원문"
    )


@pytest.mark.parametrize("sentences", [None, "문자열", [{"text": None}]])
async def test_잘못된_옛_문장_필드는_계약오류로_처리한다(sentences: Any) -> None:
    data = SUMMARY | {"agendas": [SUMMARY["agendas"][0] | {"sentences": sentences}]}

    with pytest.raises(ContextUnavailableError):
        await _source(data, []).read_summary(NOTE_ID, turn())
