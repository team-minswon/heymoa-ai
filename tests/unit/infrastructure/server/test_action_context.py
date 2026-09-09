import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from heymoa.application.dto.action_context import ActionContext, ActionContextQuery
from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_knowledge import KnowledgeReader, KnowledgeReadError
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.action_context import ReadActionContext
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.action_context import HttpActionContextReader


@pytest.fixture
def query() -> ActionContextQuery:
    return ActionContextQuery(
        KnowledgeReader(Tsid(9), Tsid(10)),
        Tsid(1),
        Tsid(2),
        ReviewReference(Tsid(3), 2),
        2,
        4,
        1,
        500,
    )


@pytest.fixture
def payload() -> dict[str, Any]:
    # 서버 ActionContextResponse의 저장 사실 형식을 독립적인 합성 입력으로 구성합니다.
    return {
        "success": True,
        "error": None,
        "data": {
            "projectId": str(Tsid(1)),
            "noteId": str(Tsid(2)),
            "reviewId": str(Tsid(7)),
            "reviewRevision": 5,
            "item": {
                "itemId": str(Tsid(3)),
                "revision": 2,
                "kind": "ACTION_ITEM",
                "content": "검토",
                "included": True,
                "citations": [{"segmentId": str(Tsid(4)), "role": "SUPPORTS"}],
                "originalProposalRef": None,
                "assigneeText": "담당 미정",
                "dueText": "내일",
            },
            "utterances": [
                {"id": str(Tsid(4)), "sequence": 8, "text": "제가 합니다"},
                {"id": str(Tsid(5)), "sequence": 9, "text": "제가 이어 합니다"},
            ],
            "segmentBindings": [
                {
                    "segmentId": str(Tsid(4)),
                    "speakerLabel": "SpeakerA",
                    "confirmed": True,
                    "participantId": str(Tsid(11)),
                    "userId": str(Tsid(21)),
                    "name": "민수",
                },
                {
                    "segmentId": str(Tsid(5)),
                    "speakerLabel": "SpeakerA",
                    "confirmed": True,
                    "participantId": str(Tsid(12)),
                    "userId": str(Tsid(22)),
                    "name": "영희",
                },
            ],
            "history": None,
            "meetingTime": None,
            "truncated": True,
        },
    }


async def read(payload: dict[str, Any], query: ActionContextQuery) -> ActionContext:
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        return await ReadActionContext(HttpActionContextReader(client, "test-token")).read(query)


async def test_같은_라벨의_발화별_정정_사용자를_하나로_합치지_않습니다(
    payload: dict[str, Any], query: ActionContextQuery
) -> None:
    result = await read(payload, query)
    assert result.bindings is not None
    assert [(binding.segment_id, binding.user_id, binding.name) for binding in result.bindings] == [
        (Tsid(4), Tsid(21), "민수"),
        (Tsid(5), Tsid(22), "영희"),
    ]
    assert [(speaker.id, speaker.name) for speaker in result.speakers] == [("SpeakerA", None)]


@pytest.mark.parametrize(
    "confirmed,participant,user,name",
    [
        (False, None, None, None),
        (True, None, None, None),
        (True, str(Tsid(11)), None, "방문자"),
        (True, str(Tsid(11)), str(Tsid(21)), "민수"),
    ],
)
async def test_미확정_비참여자_게스트_계정_연결을_구별합니다(
    payload: dict[str, Any],
    query: ActionContextQuery,
    confirmed: bool,
    participant: str | None,
    user: str | None,
    name: str | None,
) -> None:
    payload["data"]["segmentBindings"][0].update(
        confirmed=confirmed, participantId=participant, userId=user, name=name
    )
    result = await read(payload, query)
    assert result.bindings is not None
    binding = result.bindings[0]
    assert (
        binding.confirmed,
        binding.participant_id is None,
        binding.user_id is None,
        binding.name,
    ) == (confirmed, participant is None, user is None, name)


async def test_읽기_범위와_검토_기준_담당_기한을_그대로_잇습니다(
    payload: dict[str, Any], query: ActionContextQuery
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        result = await ReadActionContext(HttpActionContextReader(client, "test-token")).read(query)
    assert (
        result.review_id,
        result.review_revision,
        result.assignee_text,
        result.due_text,
        result.history,
    ) == (Tsid(7), 5, "담당 미정", "내일", None)
    assert (
        calls[0].method,
        calls[0].url.path,
        dict(calls[0].url.params),
        calls[0].headers[INTERNAL_TOKEN_HEADER],
    ) == (
        "GET",
        f"/internal/v1/notes/{Tsid(2)}/review-items/{Tsid(3)}/action-context",
        {
            "requestedBy": str(Tsid(10)),
            "workspaceId": str(Tsid(9)),
            "projectId": str(Tsid(1)),
            "revision": "2",
            "surroundingSegments": "2",
            "maxSegments": "4",
            "maxCharacters": "500",
        },
        "test-token",
    )


@pytest.mark.parametrize(
    "path",
    [
        ("history",),
        ("meetingTime",),
        ("item", "assigneeText"),
        ("item", "dueText"),
        ("item", "originalProposalRef"),
        ("segmentBindings", 0, "speakerLabel"),
        ("segmentBindings", 0, "participantId"),
        ("segmentBindings", 0, "userId"),
        ("segmentBindings", 0, "name"),
    ],
)
async def test_필수_nullable_누락을_null로_만들지_않습니다(
    payload: dict[str, Any], query: ActionContextQuery, path: tuple[str | int, ...]
) -> None:
    value = payload["data"]
    for key in path[:-1]:
        value = value[key]
    del value[path[-1]]
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await read(payload, query)


@pytest.mark.parametrize(
    "fault",
    [
        "missing-binding",
        "duplicate-binding",
        "kind",
        "role",
        "tsid",
        "revision-bool",
        "sequence-string",
        "revision-overflow",
        "unconfirmed-user",
        "history-revision",
        "numeric-time",
        "numeric-text-time",
    ],
)
async def test_잘못된_참조_타입과_화자_사실을_거절합니다(
    payload: dict[str, Any], query: ActionContextQuery, fault: str
) -> None:
    data = payload["data"]
    if fault == "missing-binding":
        data["segmentBindings"].pop()
    elif fault == "duplicate-binding":
        data["segmentBindings"].append(data["segmentBindings"][0])
    elif fault == "kind":
        data["item"]["kind"] = "DECISION"
    elif fault == "role":
        data["item"]["citations"][0]["role"] = "FUTURE_ROLE"
    elif fault == "tsid":
        data["segmentBindings"][0]["userId"] = "ZZZZZZZZZZZZZ"
    elif fault == "revision-bool":
        data["reviewRevision"] = True
    elif fault == "sequence-string":
        data["utterances"][0]["sequence"] = "8"
    elif fault == "revision-overflow":
        data["item"]["revision"] = 2**63
    elif fault == "unconfirmed-user":
        data["segmentBindings"][0]["confirmed"] = False
    elif fault == "numeric-time":
        data["meetingTime"] = 0
    elif fault == "numeric-text-time":
        data["meetingTime"] = "0"
    else:
        data["history"] = [dict(data["item"], revision=2)]
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await read(payload, query)


@pytest.mark.parametrize("history,expected", [([], ()), (["older"], (1,))])
async def test_서버가_선언한_이력_목록을_이전_revision_순서로_잇습니다(
    payload: dict[str, Any],
    query: ActionContextQuery,
    history: list[str],
    expected: tuple[int, ...],
) -> None:
    payload["data"]["history"] = [
        dict(payload["data"]["item"], revision=1, content="이전 내용") for _ in history
    ]
    result = await read(payload, query)
    assert tuple(item.reference.revision for item in result.history or ()) == expected


async def test_이름과_현재_담당_기한도_문자_예산에_포함합니다(
    payload: dict[str, Any], query: ActionContextQuery
) -> None:
    size = len("검토제가 합니다제가 이어 합니다민수영희담당 미정내일")
    with pytest.raises(KnowledgeReadError, match="INPUT_TOO_LARGE"):
        await read(payload, replace(query, max_characters=size - 1))
    result = await read(payload, replace(query, max_characters=size))
    assert result.characters == size


@pytest.mark.parametrize(
    "status,code,expected",
    [
        (401, None, "ACCESS_DENIED"),
        (403, None, "ACCESS_DENIED"),
        (503, None, "UNAVAILABLE"),
        (409, "ACTION_CONTEXT_CONFLICT", "CONFLICT"),
        (422, "ACTION_CONTEXT_LIMIT_EXCEEDED", "INPUT_TOO_LARGE"),
        (404, "PROJECT_NOT_FOUND", "NOT_FOUND"),
        (404, "NOTE_NOT_FOUND", "NOT_FOUND"),
        (404, "MEETING_REVIEW_NOT_FOUND", "NOT_FOUND"),
        (302, None, "INVALID_RESPONSE"),
    ],
)
async def test_실패_본문과_리다이렉트를_정상_빈_읽기로_바꾸지_않습니다(
    query: ActionContextQuery, status: int, code: str | None, expected: str
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status,
            headers={"Location": "https://other"},
            **(
                {"content": b"not-json"}
                if code is None
                else {"json": {"success": False, "data": None, "error": {"code": code}}}
            ),
        )

    async with httpx.AsyncClient(
        base_url="https://server", follow_redirects=True, transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(KnowledgeReadError, match=expected):
            await ReadActionContext(HttpActionContextReader(client, "t")).read(query)
    assert len(calls) == 1


@pytest.mark.parametrize("cancelled", [True, False])
async def test_취소는_전파하고_타임아웃은_조회_실패입니다(
    query: ActionContextQuery, cancelled: bool
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if cancelled:
            raise asyncio.CancelledError()
        raise httpx.ReadTimeout("timeout", request=request)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        expected = asyncio.CancelledError if cancelled else KnowledgeReadError
        with pytest.raises(expected, match=None if cancelled else "UNAVAILABLE"):
            await ReadActionContext(HttpActionContextReader(client, "t")).read(query)


async def test_시간대가_붙은_회의_시각을_그대로_잇습니다(
    payload: dict[str, Any], query: ActionContextQuery
) -> None:
    payload["data"]["meetingTime"] = "2026-09-09T10:00:00+09:00"
    result = await read(payload, query)
    assert result.meeting_time == datetime(2026, 9, 9, 10, tzinfo=timezone(timedelta(hours=9)))


async def test_시간대_없는_회의_시각을_서버_기준으로_보정하지_않습니다(
    payload: dict[str, Any], query: ActionContextQuery
) -> None:
    payload["data"]["meetingTime"] = "2026-09-09T10:00:00"
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await read(payload, query)
