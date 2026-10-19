"""회의 목록과 outgoing 연결의 단계별 재개 위치를 확인합니다."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import ToolMessage

from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.heymoa.meeting_reads import MEETINGS
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_heymoa_reads import NOTE, PROJECT, _read

OTHER = "0N0TE00000002"
REQUEST = "0REQEST000001"
SUMMARY_REQUEST = "0S0MMARY00001"
AT = "2026-10-18T01:02:03.123456Z"


def _links(reason: str = "일정을 바꿨습니다") -> dict[str, Any]:
    return {
        "sourceNoteId": NOTE,
        "requestId": REQUEST,
        "summaryRequestId": None,
        "phase": "LINKS",
        "nextLinkIndex": 2,
        "nextBeforeCreatedAt": None,
        "nextBeforeRequestId": None,
        "meetingLinks": [
            {
                "index": 0,
                "link": {
                    "source": {
                        "noteId": NOTE,
                        "proposalId": "0PR0P0SA10001",
                        "revision": 3,
                        "proposalKind": "DECISION",
                        "content": "새 일정",
                    },
                    "target": {
                        "noteId": OTHER,
                        "proposalId": "0PR0P0SA10002",
                        "revision": 2,
                        "proposalKind": "DECISION",
                        "content": "이전 일정",
                    },
                    "kind": "SUPERSEDES",
                    "reason": reason,
                    "evidenceSequences": [4, 9],
                },
            }
        ],
        "agendaLinks": [
            {
                "index": 1,
                "link": {
                    "source": {"noteId": NOTE, "agendaId": "0AGENDA000001"},
                    "target": {"noteId": OTHER, "agendaId": "0AGENDA000002"},
                },
            }
        ],
        "conflicts": [],
        "notes": [
            {"noteId": NOTE, "title": "뒤 회의", "startedAt": AT},
            {"noteId": OTHER, "title": "앞 회의", "startedAt": AT},
        ],
        "inspectedLinks": 2,
        "callbackQueries": 1,
        "hasMore": True,
        "stopReason": "LIMIT",
    }


async def test_동일_시각_회의의_다음_위치를_시각과_ID로_함께_보낸다() -> None:
    page = {
        "meetings": [{"noteId": OTHER, "title": "앞 회의", "startedAt": AT}],
        "nextStartedAt": AT,
        "nextNoteId": OTHER,
        "hasMore": True,
    }
    seen, result = await _read(
        "workspace_project_meetings",
        {"project": "P1", "after_started_at": AT, "after_note_id": NOTE, "limit": 7},
        page,
    )
    assert (seen[0].url.path, dict(seen[0].url.params), json.loads(result.text), result.found) == (
        f"/internal/v2/projects/{PROJECT}/query/meetings",
        {"afterStartedAt": AT, "afterNoteId": NOTE, "limit": "7"},
        {"references": {"N2": {"noteId": OTHER}}, **page},
        1,
    )


@pytest.mark.parametrize("summary_id", [None, SUMMARY_REQUEST], ids=["RELATIONS만", "두원본"])
async def test_outgoing_위치를_유지하고_명제와_안건_연결의_원본을_모두_남긴다(
    summary_id: str | None,
) -> None:
    page = _links() | {"summaryRequestId": summary_id, "nextLinkIndex": 4}
    page["meetingLinks"][0]["index"] = 2
    page["agendaLinks"][0]["index"] = 3
    seen, result = await _read(
        "workspace_meeting_outgoing_links",
        {
            "project": "P1",
            "source_note": "N1",
            "request_id": REQUEST,
            "summary_request_id": summary_id,
            "phase": "LINKS",
            "after_link_index": 2,
            "limit": 5,
        },
        page,
    )
    query = {"requestId": REQUEST, "phase": "LINKS", "afterLinkIndex": "2", "limit": "5"}
    if summary_id:
        query["summaryRequestId"] = summary_id
    assert (seen[0].url.path, dict(seen[0].url.params), json.loads(result.text), result.found) == (
        f"/internal/v2/projects/{PROJECT}/query/meetings/{NOTE}/links",
        query,
        {"references": {"N1": {"noteId": NOTE}, "N2": {"noteId": OTHER}}, **page},
        2,
    )


async def test_callback_예산의_빈_검사창은_다음_위치를_보존하고_추가_호출하지_않는다() -> None:
    page = _links() | {
        "requestId": None,
        "phase": "RELATIONS",
        "nextLinkIndex": None,
        "nextBeforeCreatedAt": AT,
        "nextBeforeRequestId": REQUEST,
        "meetingLinks": [],
        "agendaLinks": [],
        "notes": [],
        "inspectedLinks": 0,
        "stopReason": "QUERY_LIMIT",
    }
    seen, result = await _read(
        "workspace_meeting_outgoing_links",
        {
            "project": "P1",
            "source_note": "N1",
            "before_created_at": AT,
            "before_request_id": REQUEST,
        },
        page,
    )
    assert (
        len(seen),
        dict(seen[0].url.params),
        json.loads(result.text),
        result.found,
        result.failed,
    ) == (
        1,
        {"beforeCreatedAt": AT, "beforeRequestId": REQUEST},
        {"references": {}, **page},
        0,
        False,
    )


async def test_노드_예산_중단은_같은_연결_위치_0을_보존한다() -> None:
    page = _links() | {
        "nextLinkIndex": 0,
        "meetingLinks": [],
        "agendaLinks": [],
        "notes": [],
        "inspectedLinks": 0,
        "stopReason": "NODE_LIMIT",
    }
    _, result = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": "N1"}, page
    )
    assert (result.failed, json.loads(result.text)["nextLinkIndex"]) == (False, 0)


async def test_긴_연결_본문_앞에_재개_위치와_종료_사유가_남는다() -> None:
    _, result = await _read(
        "workspace_meeting_outgoing_links",
        {"project": "P1", "source_note": "N1"},
        _links("긴 본문" * RENDERING.tool_result_chars) | {"summaryRequestId": SUMMARY_REQUEST},
    )
    message = normalize_output(
        default_catalog(RENDERING),
        ToolMessage(
            content=result.text,
            artifact=result,
            name="workspace_meeting_outgoing_links",
            tool_call_id="m1",
        ),
    )
    assert all(
        fragment in message.content
        for fragment in [
            '"nextLinkIndex": 2',
            f'"requestId": "{REQUEST}"',
            f'"summaryRequestId": "{SUMMARY_REQUEST}"',
            '"phase": "LINKS"',
            '"nextBeforeCreatedAt": null',
            '"nextBeforeRequestId": null',
            '"stopReason": "LIMIT"',
            '"hasMore": true',
            '"callbackQueries": 1',
        ]
    )


@pytest.mark.parametrize("next_index", [0, 2], ids=["노드예산0", "양수위치"])
async def test_SUMMARY만_있는_연결의_다음_위치와_null_원본을_유지한다(next_index: int) -> None:
    page = _links() | {
        "requestId": None,
        "summaryRequestId": SUMMARY_REQUEST,
        "meetingLinks": [],
    }
    if next_index == 0:
        page |= {
            "nextLinkIndex": 0,
            "agendaLinks": [],
            "notes": page["notes"][:1],
            "inspectedLinks": 0,
            "stopReason": "NODE_LIMIT",
        }
    _, first = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": "N1"}, page
    )
    raw = json.loads(first.text)
    end = (
        page
        if next_index == 0
        else page
        | {
            "hasMore": False,
            "nextLinkIndex": None,
            "agendaLinks": [],
            "notes": page["notes"][:1],
            "stopReason": "EXHAUSTED",
        }
    )
    args = {
        "project": "P1",
        "source_note": "N1",
        "summary_request_id": raw["summaryRequestId"],
        "phase": raw["phase"],
        "after_link_index": raw["nextLinkIndex"],
        "limit": 1,
    }
    seen, next_page = await _read("workspace_meeting_outgoing_links", args, end)
    retried, retry = await _read("workspace_meeting_outgoing_links", args, end)

    assert (
        first.failed,
        raw["requestId"],
        first.found,
        dict(seen[0].url.params),
        str(seen[0].url),
        next_page.text,
        json.loads(next_page.text)["hasMore"],
        retry.failed,
    ) == (
        False,
        None,
        0 if next_index == 0 else 1,
        {
            "summaryRequestId": SUMMARY_REQUEST,
            "phase": "LINKS",
            "afterLinkIndex": str(next_index),
            "limit": "1",
        },
        str(retried[0].url),
        retry.text,
        next_index == 0,
        False,
    )


@pytest.mark.parametrize("before", [None, AT], ids=["단계만전환", "이전원본탐색"])
async def test_SUMMARY_탐색은_고른_RELATIONS와_탐색_위치를_함께_보존한다(
    before: str | None,
) -> None:
    page = _links() | {
        "phase": "SUMMARY",
        "nextLinkIndex": None,
        "nextBeforeCreatedAt": before,
        "nextBeforeRequestId": REQUEST if before else None,
        "meetingLinks": [],
        "agendaLinks": [],
        "stopReason": "QUERY_LIMIT",
    }
    _, first = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": "N1"}, page
    )
    raw = json.loads(first.text)
    args = {
        "project": "P1",
        "source_note": "N1",
        "phase": raw["phase"],
        "request_id": raw["requestId"],
        "before_created_at": raw["nextBeforeCreatedAt"],
        "before_request_id": raw["nextBeforeRequestId"],
    }
    seen, resumed = await _read("workspace_meeting_outgoing_links", args, _links())
    expected = {"requestId": REQUEST, "phase": "SUMMARY"}
    if before:
        expected |= {"beforeCreatedAt": before, "beforeRequestId": REQUEST}

    assert (
        first.failed,
        first.found,
        raw["hasMore"],
        dict(seen[0].url.params),
        resumed.failed,
    ) == (
        False,
        0,
        True,
        expected,
        False,
    )


async def test_conflicts만_있어도_한건이며_승인_끝점과_정확한_판을_보존한다() -> None:
    page = _links()
    conflict = page["meetingLinks"][0]
    conflict["link"]["target"] = {
        "type": "APPROVED",
        "itemId": "0APPR0VED0001",
        "noteId": None,
        "proposalId": None,
        "revision": 2,
        "proposalKind": "DECISION",
        "content": "승인된 결정",
    }
    conflict["link"]["kind"] = "CONTRADICTS"
    page |= {
        "meetingLinks": [],
        "agendaLinks": [],
        "conflicts": [conflict],
        "hasMore": False,
        "nextLinkIndex": None,
        "stopReason": "EXHAUSTED",
    }
    _, result = await _read(
        "workspace_meeting_outgoing_links", {"project": "P1", "source_note": "N1"}, page
    )

    assert (result.failed, result.found, json.loads(result.text)["conflicts"]) == (
        False,
        1,
        [conflict],
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"nextLinkIndex": None},
        {"stopReason": "EXHAUSTED"},
        {"hasMore": False},
        {"nextBeforeCreatedAt": AT},
        {"requestId": None},
        {"phase": "UNKNOWN"},
        {"phase": "SUMMARY"},
        {"nextBeforeCreatedAt": AT, "nextBeforeRequestId": REQUEST},
        {"phase": "SUMMARY", "hasMore": False, "nextLinkIndex": None},
        {"notes": [{"noteId": "wrong", "title": "회의", "startedAt": AT}]},
    ],
)
async def test_잘못된_회의_연결_경계는_빈_성공으로_바꾸지_않는다(changes: dict[str, Any]) -> None:
    seen, result = await _read(
        "workspace_meeting_outgoing_links",
        {"project": "P1", "source_note": "N1"},
        _links() | changes,
    )
    assert (len(seen), result.failed) == (1, True)


@pytest.mark.parametrize("status", [403, 409, 503])
async def test_연결_조회_실패는_구형_프로젝트_전체_조회로_우회하지_않는다(status: int) -> None:
    seen, result = await _read(
        "workspace_meeting_outgoing_links",
        {"project": "P1", "source_note": "N1"},
        response=httpx.Response(
            status,
            json={"success": False, "error": {"code": "QUERY_FAILURE", "message": "읽기 실패"}},
        ),
    )
    assert (len(seen), result.failed) == (1, True)


@pytest.mark.parametrize(
    "name,args",
    [
        ("workspace.project_meetings", {"project": "P1", "after_started_at": AT}),
        (
            "workspace.meeting_outgoing_links",
            {"project": "P1", "source_note": "N1", "after_link_index": 2},
        ),
        (
            "workspace.meeting_outgoing_links",
            {"project": "P1", "source_note": "N1", "before_created_at": AT},
        ),
        (
            "workspace.meeting_outgoing_links",
            {
                "project": "P1",
                "source_note": "N1",
                "request_id": REQUEST,
                "before_created_at": AT,
                "before_request_id": REQUEST,
            },
        ),
    ],
)
def test_서로_다른_종류의_페이지_위치를_섞지_않는다(name: str, args: dict[str, Any]) -> None:
    op = next(op for op in MEETINGS if op.name == name)
    with pytest.raises(ValueError):
        op.args.model_validate(args)
