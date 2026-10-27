"""회의록 항목 변경분 읽기 (APP-1462). 응답 모양은 server `MeetingRecordChangesResponse` 입니다."""

from typing import Any

import httpx
import pytest

from heymoa.application.dto.meeting_record import (
    MeetingRecordChangesDto,
    MeetingRecordChangesReadDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto, KnowledgeReadError
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server.meeting_records import HttpMeetingRecords

PROJECT = parse_tsid("0HZX2K7M9Q4AE")
NOTE = parse_tsid("0HZX2K7M9Q4AB")
ITEM = parse_tsid("0HZX2K7M9Q4AN")
READER = KnowledgeReaderDto(parse_tsid("0HZX2K7M9Q4AD"), parse_tsid("0HZX2K7M9Q4AC"))


def _changes(**data: object) -> dict[str, Any]:
    body: dict[str, Any] = {
        "approvalVersion": 6,
        "items": [
            {
                "itemId": str(ITEM),
                "revision": 2,
                "noteId": str(NOTE),
                "approvalVersion": 5,
                "kind": "ACTION_ITEM",
                "content": "배포 체크리스트를 만든다",
                "assignee": {"type": "USER", "id": "0HZX2K7M9Q4AF", "name": "민수"},
                "due": "2026-11-30",
                "evidence": ["0HZX2K7M9Q4AG"],
            }
        ],
        "hasMore": False,
        "nextCursor": None,
    }
    return {"success": True, "data": {**body, **data}, "error": None}


async def _read(
    respond: httpx.Response, query: MeetingRecordChangesReadDto, calls: list[httpx.Request]
) -> MeetingRecordChangesDto:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return respond

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(handle)
    ) as client:
        return await HttpMeetingRecords(client, "t").read_changes(READER, query)


@pytest.mark.asyncio
async def test_변경분은_항목의_노트_ID_판_본문과_현재_판을_읽고_나머지는_버린다() -> None:
    changes = await _read(
        httpx.Response(200, json=_changes()), MeetingRecordChangesReadDto(PROJECT, 4), []
    )
    assert (
        changes.approval_version,
        [(item.note_id, item.item_id, item.revision, item.content) for item in changes.items],
        changes.cursor,
    ) == (6, [(NOTE, ITEM, 2, "배포 체크리스트를 만든다")], None)


@pytest.mark.asyncio
async def test_요청은_회의록_경로에_읽는_사람과_since_와_이어_읽을_자리를_싣는다() -> None:
    calls: list[httpx.Request] = []
    await _read(
        httpx.Response(200, json=_changes()), MeetingRecordChangesReadDto(PROJECT, 4, "c-2"), calls
    )
    params = calls[0].url.params
    assert (
        calls[0].url.path,
        params["workspaceId"],
        params["requestedBy"],
        params["since"],
        params["cursor"],
        params["limit"],
        calls[0].headers["X-Internal-Token"],
    ) == (
        f"/internal/v1/projects/{PROJECT}/meeting-records/changes",
        str(READER.workspace_id),
        str(READER.requested_by),
        "4",
        "c-2",
        "100",
        "t",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data",
    [
        {"hasMore": True, "nextCursor": None},
        {"hasMore": False, "nextCursor": "c-3"},
    ],
    ids=["more-without-cursor", "cursor-without-more"],
)
async def test_이어_읽기_표시와_자리가_어긋나면_응답_오류다(data: dict[str, object]) -> None:
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await _read(
            httpx.Response(200, json=_changes(**data)), MeetingRecordChangesReadDto(PROJECT, 4), []
        )


@pytest.mark.asyncio
async def test_같은_항목이_두_번_오면_응답_오류다() -> None:
    payload = _changes()
    payload["data"]["items"] *= 2
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await _read(httpx.Response(200, json=payload), MeetingRecordChangesReadDto(PROJECT, 4), [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "failure"),
    [
        (409, "PROJECT_KNOWLEDGE_CONFLICT", "CONFLICT"),
        (404, "PROJECT_NOT_FOUND", "NOT_FOUND"),
        (404, "WORKSPACE_NOT_FOUND", "ACCESS_DENIED"),
        (401, "UNAUTHORIZED", "UNAUTHORIZED"),
        (503, None, "UNAVAILABLE"),
    ],
)
async def test_서버_실패는_지식_변경분과_같은_사유로_옮긴다(
    status: int, code: str | None, failure: str
) -> None:
    body = {"success": False, "data": None, "error": {"code": code, "message": "x"}}
    with pytest.raises(KnowledgeReadError, match=failure):
        await _read(httpx.Response(status, json=body), MeetingRecordChangesReadDto(PROJECT, 4), [])
