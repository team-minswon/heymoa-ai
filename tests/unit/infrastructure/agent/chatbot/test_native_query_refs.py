"""실제 직접 도구의 성공만 턴 종료의 읽은 회의 refs로 이어집니다."""

from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from heymoa.application.dto.turn_events import NoteRef, TurnFinished
from heymoa.infrastructure.server.agent_api import AgentApi
from tests.doubles.chat_models import ScriptedModel
from tests.factories.notes import TITLE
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

RAW = "0AN0THER00001"


def _page(kind: str) -> dict[str, Any]:
    if kind == "agendas":
        return {
            "agendas": [{"agendaId": "0000000000002", "title": "배포"}],
            "hasMore": False,
            "nextAgendaId": None,
        }
    if kind == "proposals":
        return {
            "proposals": [{"proposalId": "0000000000003", "revision": 2, "content": "배포합니다"}],
            "hasMore": False,
            "nextProposalId": None,
            "nextRevision": None,
        }
    return {
        "segments": [{"sequence": 7, "text": "원문 발언"}],
        "hasMore": False,
        "nextAfterSequence": None,
        "throughSequence": 7,
        "meetingEnded": True,
    }


async def _read_turn(
    kind: str, note: str = NOTE, *, status: int = 200, role: str = "root"
) -> tuple[list[httpx.Request], TurnFinished, ToolMessage]:
    # HTTP와 종료 refs를 같은 실행에서 대조하므로 턴 조립을 함께 둡니다.
    name = "workspace_note" if kind == "metadata" else f"workspace_note_{kind}"
    args = {"note": note}
    if kind == "outgoing":
        name, args = "workspace_meeting_outgoing_links", {"project": PROJECT, "source_note": note}
    call = AIMessage("", tool_calls=[_call(name, args, "read")])
    subject = ScriptedModel(
        replies=[
            call,
            AIMessage("확인했습니다.") if role == "root" else _report(findings=[], refs=[]),
        ]
    )
    models = {"chat/base": subject}
    if role != "root":
        models = {
            "chat/base": _orchestrator(
                _call(
                    "workspace_explore", {"question": "회의 확인", "goal": "회의 확인"}, "delegate"
                )
            ),
            "explorers/workspace": subject,
        }
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = {"noteId": note, "title": "헤더"} if kind == "metadata" else _page(kind)
        if kind == "outgoing":
            data = _links()
        return httpx.Response(
            status,
            json={
                "success": status == 200,
                "data": data if status == 200 else None,
                "error": None if status == 200 else {"code": "AGENT_SCOPE_DENIED"},
            },
        )

    async with httpx.AsyncClient(
        base_url="http://server", transport=httpx.MockTransport(handle)
    ) as client:
        events = await _turn(
            _graph_runner(models, POLICIES, AgentApi(client, "token", None)), note_ids=()
        )
    finished = next(event for event in events if isinstance(event, TurnFinished))
    answer = next(
        message
        for message in subject.prompts[-1]
        if isinstance(message, ToolMessage) and message.tool_call_id == "read"
    )
    return seen, finished, answer


@pytest.mark.parametrize("kind", ["agendas", "proposals", "transcript"])
async def test_카드_없는_원문_성공은_기존_회의_이름으로_턴_refs에_남는다(kind: str) -> None:
    seen, finished, answer = await _read_turn(kind)

    assert ([request.url.path for request in seen], answer.status, finished.refs) == (
        [f"/internal/v2/notes/{NOTE}/query/{kind}"],
        "success",
        (NoteRef(NOTE, TITLE),),
    )


async def test_목록에_없는_raw_ID의_성공도_이름을_지어내지_않고_refs에_남는다() -> None:
    seen, finished, answer = await _read_turn("transcript", RAW)

    assert ([request.url.path for request in seen], answer.status, finished.refs) == (
        [f"/internal/v2/notes/{RAW}/query/transcript"],
        "success",
        (NoteRef(RAW, "회의"),),
    )


@pytest.mark.parametrize("status", [403, 503])
async def test_원문_HTTP_실패는_읽은_회의로_등록하지_않는다(status: int) -> None:
    seen, finished, answer = await _read_turn("transcript", status=status)

    assert (len(seen), answer.status, finished.refs) == (1, "error", ())


async def test_역할_밖_원문은_HTTP와_refs_없이_거절한다() -> None:
    seen, finished, answer = await _read_turn("transcript", role="workspace")

    assert (seen, answer.status, finished.refs) == ([], "error", ())


async def test_회의_헤더는_읽어도_원문_refs로_등록하지_않는다() -> None:
    seen, finished, answer = await _read_turn("metadata")

    assert ([request.url.path for request in seen], answer.status, finished.refs) == (
        [f"/internal/v1/notes/{NOTE}"],
        "success",
        (),
    )


@pytest.mark.parametrize("status", [200, 403])
async def test_outgoing은_성공한_출발_회의만_refs에_남기고_끝점_헤더는_추가하지_않는다(
    status: int,
) -> None:
    seen, finished, answer = await _read_turn("outgoing", status=status)

    assert ([request.url.path for request in seen], answer.status, finished.refs) == (
        [f"/internal/v2/projects/{PROJECT}/query/meetings/{NOTE}/links"],
        "success" if status == 200 else "error",
        (NoteRef(NOTE, "뒤 회의"),) if status == 200 else (),
    )
