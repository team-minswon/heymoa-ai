import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.project_analysis.summary import DescriptionSourceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeItemReadDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge"
PROJECT = parse_tsid("0HZX2K7M9Q4AE")
ITEM = parse_tsid("0HZX2K7M9Q4AN")
PAGE = KnowledgePageDto(None, 50)
READER = KnowledgeReaderDto(parse_tsid("0HZX2K7M9Q4AD"), parse_tsid("0HZX2K7M9Q4AC"))


def fixture(name: str) -> dict[str, Any]:
    # APP-462 owner OpenAPI a62eaa4의 문서화 응답입니다.
    value: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text())
    return value


@pytest.mark.asyncio
async def test_kind_를_주면_목록_요청에_싣고_안_주면_싣지_않는다() -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=fixture("items"))

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader = HttpProjectKnowledge(client, "internal-test")
        await reader.read_items(
            READER, KnowledgeItemsReadDto(PROJECT, None, PAGE, ProposalKind.ACTION_ITEM)
        )
        await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, None, PAGE))

    assert [x.url.params.get("kind") for x in calls] == ["ACTION_ITEM", None]


@pytest.mark.asyncio
async def test_서버_문서의_세_조회_응답을_읽고_생성_요청을_보내지_않습니다() -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        name = (
            "summary"
            if request.url.path.endswith("concept-summary")
            else "items"
            if request.url.path.endswith("items")
            else "item"
        )
        return httpx.Response(200, json=fixture(name))

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader: ProjectKnowledge = HttpProjectKnowledge(client, "internal-test")
        items = await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, None, PAGE))
        item = await reader.read_item(READER, KnowledgeItemReadDto(PROJECT, ITEM, 4, PAGE, PAGE))
        summary = await reader.read_summary(READER, PROJECT, 4)
    assert items.page.after == ITEM and items.page.more
    assert item.relations is not None
    assert item.relations.items[0].relation.kind == "NEW_KIND"
    assert item.relations.items[0].relation.conditions == "승인 조건"
    assert item.relations.items[0].current is True
    assert summary.status == "FAILED" and summary.stale is True
    assert summary.generation is not None and summary.result is not None
    assert summary.generation.approval_version == 4 and summary.result.approval_version == 3
    source = summary.result.statements[0].sources[1]
    assert isinstance(source, DescriptionSourceDto) and source.revision == 1
    assert all(
        x.method == "GET" and x.headers["X-Internal-Token"] == "internal-test" for x in calls
    )
    assert all(
        x.url.params["requestedBy"] == str(READER.requested_by)
        and x.url.params["workspaceId"] == str(READER.workspace_id)
        for x in calls
    )


@pytest.mark.asyncio
async def test_근거만_이어_읽으면_관계는_null로_보존합니다() -> None:
    data = fixture("item")
    data["data"]["relations"] = None
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        result = await HttpProjectKnowledge(client, "t").read_item(
            READER,
            KnowledgeItemReadDto(
                PROJECT,
                ITEM,
                4,
                relations=None,
                evidence=KnowledgePageDto(parse_tsid("0HZX2K7M9Q4AG"), 1),
            ),
        )
    assert result.evidence is not None
    assert result.relations is None and result.evidence.more
    assert dict(calls[0].url.params) == {
        "workspaceId": str(READER.workspace_id),
        "requestedBy": str(READER.requested_by),
        "approvalVersion": "4",
        "relationLimit": "0",
        "evidenceLimit": "1",
        "afterEvidenceId": "0HZX2K7M9Q4AG",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,code,expected",
    [
        (401, "UNAUTHORIZED", "ACCESS_DENIED"),
        (403, "FORBIDDEN", "ACCESS_DENIED"),
        (404, "NOT_FOUND", "NOT_FOUND"),
        (404, "WORKSPACE_NOT_FOUND", "ACCESS_DENIED"),
        (404, "PROJECT_NOT_FOUND", "NOT_FOUND"),
        (409, "PROJECT_KNOWLEDGE_CONFLICT", "CONFLICT"),
        (503, "PROJECT_KNOWLEDGE_UNAVAILABLE", "UNAVAILABLE"),
        (409, "OTHER_ERROR", "INVALID_RESPONSE"),
        (302, "REDIRECT", "INVALID_RESPONSE"),
    ],
)
async def test_오류와_리다이렉트를_빈_목록으로_숨기지_않습니다(
    status: int, code: str, expected: str
) -> None:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status,
            headers={"Location": "https://other"},
            json={"success": False, "data": None, "error": {"code": code}},
        )

    async with httpx.AsyncClient(
        base_url="https://server", follow_redirects=True, transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(KnowledgeReadError, match=expected):
            await HttpProjectKnowledge(client, "t").read_items(
                READER, KnowledgeItemsReadDto(PROJECT, None, PAGE)
            )
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "cursor",
        "empty-more",
        "duplicate",
        "version",
        "historical",
        "missing",
        "error-envelope",
        "bool-version",
    ],
)
async def test_부분_응답과_다른_판을_완전한_승인_목록으로_받지_않습니다(fault: str) -> None:
    payload = fixture("items")
    data = payload["data"]
    expected = "INVALID_RESPONSE"
    if fault == "cursor":
        data["nextAfterId"] = "0HZX2K7M9Q4AM"
    elif fault == "empty-more":
        data["items"] = []
    elif fault == "duplicate":
        data["items"] *= 2
    elif fault == "version":
        data["approvalVersion"] = 5
        expected = "CONFLICT"
    elif fault == "historical":
        data["items"][0]["current"] = False
    elif fault == "missing":
        del data["items"]
    elif fault == "bool-version":
        data["approvalVersion"] = True
    else:
        payload["success"] = False
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        with pytest.raises(KnowledgeReadError, match=expected):
            await HttpProjectKnowledge(client, "t").read_items(
                READER, KnowledgeItemsReadDto(PROJECT, 4, PAGE)
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault,value",
    [
        ("assignee", {"type": "USER", "id": "0HZX2K7M9Q4AC"}),
        ("assignee", {"type": "SPEAKER_LABEL", "noteId": "0HZX2K7M9Q4AC"}),
        ("due", "다음 주"),
        ("kind", "DECISION"),
    ],
    ids=["person-without-name", "speaker-label-without-label", "due-text", "decision-assignee"],
)
async def test_종류에_맞지_않는_담당이나_날짜가_아닌_기한은_응답_오류입니다(
    fault: str, value: object
) -> None:
    """`kind` 는 담당·기한을 그대로 둔 채 할 일을 결정으로 바꿉니다."""
    payload = fixture("items")
    entry = payload["data"]["items"][0]
    entry[fault] = value
    if fault == "kind":
        entry["taskStatus"] = None
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
            await HttpProjectKnowledge(client, "t").read_items(
                READER, KnowledgeItemsReadDto(PROJECT, 4, PAGE)
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["project", "stale", "source", "missing-result"])
async def test_요약의_소속과_성공_기준을_섞지_않습니다(fault: str) -> None:
    payload = fixture("summary")
    data = payload["data"]
    if fault == "project":
        data["projectId"] = str(ITEM)
    elif fault == "stale":
        data["stale"] = False
    elif fault == "source":
        data["result"]["summary"]["statements"][0]["sources"][1]["item"] = data["result"][
            "summary"
        ]["statements"][0]["sources"][0]["item"]
    else:
        del data["result"]
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
            await HttpProjectKnowledge(client, "t").read_summary(READER, PROJECT)


@pytest.mark.asyncio
async def test_정상_빈_목록과_미접수_요약은_실패가_아닙니다() -> None:
    payload = fixture("summary")
    payload["data"].update(status="NOT_REQUESTED", generation=None, result=None, stale=None)

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("items"):
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "approvalVersion": 0,
                        "items": [],
                        "hasMore": False,
                        "nextAfterId": None,
                    },
                    "error": None,
                },
            )
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        reader = HttpProjectKnowledge(client, "t")
        items = await reader.read_items(READER, KnowledgeItemsReadDto(PROJECT, None, PAGE))
        summary = await reader.read_summary(READER, PROJECT)
    assert items.page.items == () and items.page.more is False
    assert summary.result is None and summary.stale is None


@pytest.mark.asyncio
async def test_응답_모양이_깨지면_걸린_필드를_로그에_남깁니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """채팅은 이 실패를 '못 읽음' 으로 접고 로그를 안 남깁니다. 어긋난 필드는 여기서만 보입니다."""
    payload = fixture("items")
    del payload["data"]["items"][0]["kind"]
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        with caplog.at_level(logging.WARNING), pytest.raises(KnowledgeReadError):
            await HttpProjectKnowledge(client, "t").read_items(
                READER, KnowledgeItemsReadDto(PROJECT, 4, PAGE)
            )

    assert "fields=items.0.kind:missing" in caplog.text


def _changes(**data: object) -> dict[str, Any]:
    """변경분 응답입니다(APP-921 서버가 확인한 이름)."""
    item = fixture("items")["data"]["items"][0]
    body = {
        "approvalVersion": 6,
        "items": [item],
        "endedItemIds": ["0HZX2K7M9Q4AM"],
        "hasMore": False,
        "nextCursor": None,
    }
    return {"success": True, "data": {**body, **data}, "error": None}


async def _read_changes(
    payload: dict[str, Any], query: KnowledgeChangesReadDto, calls: list[httpx.Request]
) -> KnowledgeChangesDto:
    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        return await HttpProjectKnowledge(client, "t").read_changes(READER, query)


@pytest.mark.asyncio
async def test_변경분은_그_판_이후_바뀐_항목과_끝난_항목과_현재_판을_읽는다() -> None:
    calls: list[httpx.Request] = []
    changes = await _read_changes(_changes(), KnowledgeChangesReadDto(PROJECT, 4), calls)
    assert (
        changes.approval_version,
        [item.reference.id for item in changes.items],
        changes.ended,
        changes.cursor,
    ) == (6, [ITEM], (parse_tsid("0HZX2K7M9Q4AM"),), None)


@pytest.mark.asyncio
async def test_변경분_요청은_since_와_이어_읽을_자리를_싣는다() -> None:
    calls: list[httpx.Request] = []
    await _read_changes(_changes(), KnowledgeChangesReadDto(PROJECT, 4, "c-2"), calls)
    params = calls[0].url.params
    assert (calls[0].url.path, params["since"], params["cursor"], params["limit"]) == (
        f"/internal/v1/projects/{PROJECT}/knowledge/changes",
        "4",
        "c-2",
        "100",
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
async def test_이어_읽기_표시와_자리가_어긋난_변경분은_응답_오류다(data: dict[str, object]) -> None:
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await _read_changes(_changes(**data), KnowledgeChangesReadDto(PROJECT, 4), [])


@pytest.mark.asyncio
async def test_회의에서_온_관계는_이유가_없고_근거가_비어도_읽는다() -> None:
    payload = fixture("item")
    relation = payload["data"]["relations"]["items"][0]
    relation.update(reason=None, evidence=[])
    async with httpx.AsyncClient(
        base_url="https://server",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        item = await HttpProjectKnowledge(client, "t").read_item(
            READER, KnowledgeItemReadDto(PROJECT, ITEM, 4, PAGE, PAGE)
        )
    assert item.relations is not None
    assert (item.relations.items[0].relation.reason, item.relations.items[0].relation.evidence) == (
        None,
        (),
    )


@pytest.mark.asyncio
async def test_바뀐_항목과_끝난_항목에_같은_항목이_오면_응답_오류다() -> None:
    """서버는 한 항목을 둘에 함께 싣지 않습니다(APP-921). 오면 계약을 어긴 응답입니다."""
    payload = _changes(endedItemIds=[str(ITEM)])
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await _read_changes(payload, KnowledgeChangesReadDto(PROJECT, 4), [])
