"""APP-568 관계 조회 표본(docs spec @ d035cd5, 서버 세션이 확인한 키 이름)으로 어댑터가 요청과
응답의 일치만 보는지 봅니다. 서버 구현이 들어가 생성 계약이 나오면 표본을 원문으로 바꿉니다."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.knowledge_graph import FrontierExpansion, FrontierRead
from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.dto.project_knowledge import (
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.knowledge_graph import KnowledgeGraph
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures/knowledge_graph/relations.json"
PROJECT = parse_tsid("0HZX2K7M9Q4AE")
TASK = ApprovedReference(parse_tsid("0HZX2K7M9Q4AN"), 2)
DECISION = ApprovedReference(parse_tsid("0HZX2K7M9Q4AM"), 1)
ISSUE = ApprovedReference(parse_tsid("0HZX2K7M9Q4AQ"), 1)
READER = KnowledgeReader(parse_tsid("0HZX2K7M9Q4AD"), parse_tsid("0HZX2K7M9Q4AC"))


def payload() -> dict[str, Any]:
    value: dict[str, Any] = json.loads(FIXTURE.read_text())
    return value


def read(
    frontier: tuple[ApprovedReference, ...] = (TASK,),
    direction: TraversalDirection = TraversalDirection.BOTH,
    version: int = 4,
) -> FrontierRead:
    return FrontierRead(PROJECT, version, frontier, direction, KnowledgePage(None, 50))


async def expand(
    respond: dict[str, Any] | Callable[[httpx.Request], httpx.Response],
    query: FrontierRead,
    calls: list[httpx.Request] | None = None,
) -> FrontierExpansion:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if callable(respond):
            return respond(request)
        return httpx.Response(200, json=respond)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(handler)
    ) as client:
        graph: KnowledgeGraph = HttpKnowledgeGraph(client, "internal-test")
        return await graph.expand_frontier(READER, query)


@pytest.mark.asyncio
async def test_표본의_관계와_양_끝점을_우리_값으로_옮깁니다() -> None:
    result = await expand(payload(), read())

    assert (
        {x.id for x in result.relations},
        {x.reference for x in result.endpoints},
        result.after,
    ) == (
        {parse_tsid("0K9GVJT2C4Q1Z"), parse_tsid("0K9GVJT2C4Q20")},
        {TASK, DECISION, ISSUE},
        None,
    )


@pytest.mark.asyncio
async def test_frontier_는_itemId_반복이고_revision_은_안_보내며_한_홉만_시킵니다() -> None:
    """승인 버전 하나가 모든 항목의 revision 을 고정하므로 revision 은 계약에 없습니다."""
    calls: list[httpx.Request] = []

    await expand(payload(), read((TASK, DECISION)), calls)

    params = calls[0].url.params
    assert (
        calls[0].url.path,
        params.get_list("itemId"),
        "itemRevisions" in params,
        params["direction"],
        params["approvalVersion"],
        params["hops"],
        params["limit"],
    ) == (
        f"/internal/v1/projects/{PROJECT}/knowledge/relations",
        ["0HZX2K7M9Q4AN", "0HZX2K7M9Q4AM"],
        False,
        "BOTH",
        "4",
        "1",
        "50",
    )


@pytest.mark.asyncio
async def test_잘리면_frontier_를_반으로_갈라_다시_읽어_합칩니다() -> None:
    """서버는 이어 읽기 커서를 주지 않습니다. 잘림은 요청이 과했다는 신호라 좁혀서 다시 부릅니다."""
    full = payload()
    calls: list[list[str]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        ids = request.url.params.get_list("itemId")
        calls.append(ids)
        if len(ids) > 1:
            body = json.loads(json.dumps(full))
            body["data"].update(relations=[], items=[], truncated=True, truncatedAtHop=1)
            return httpx.Response(200, json=body)
        keep = {"0HZX2K7M9Q4AN": "0K9GVJT2C4Q1Z", "0HZX2K7M9Q4AM": "0K9GVJT2C4Q1Z"}
        body = json.loads(json.dumps(full))
        body["data"]["relations"] = [
            r for r in body["data"]["relations"] if r["id"] == keep[ids[0]]
        ]
        return httpx.Response(200, json=body)

    result = await expand(respond, read((TASK, DECISION)))

    assert (calls, {x.id for x in result.relations}) == (
        [["0HZX2K7M9Q4AN", "0HZX2K7M9Q4AM"], ["0HZX2K7M9Q4AN"], ["0HZX2K7M9Q4AM"]],
        {parse_tsid("0K9GVJT2C4Q1Z")},
    )


@pytest.mark.asyncio
async def test_항목_하나짜리_frontier_가_잘리면_더_줄일_수_없어_상한_초과입니다() -> None:
    body = payload()
    body["data"].update(truncated=True, truncatedAtHop=1)

    with pytest.raises(KnowledgeReadError, match="INPUT_TOO_LARGE"):
        await expand(body, read())


@pytest.mark.asyncio
async def test_읽은_판이_요청과_다르면_충돌입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await expand(payload(), read(version=5))


@pytest.mark.asyncio
async def test_관계가_가리키지_않는_끝점은_걸러서_넘깁니다() -> None:
    body = payload()
    stray = dict(body["data"]["items"][1])
    stray["reference"] = {"itemId": "0HZX2K7M9Q4AR", "revision": 1, "type": "APPROVED"}
    body["data"]["items"].append(stray)

    result = await expand(body, read())

    assert {x.reference for x in result.endpoints} == {TASK, DECISION, ISSUE}


@pytest.mark.asyncio
async def test_요청_방향으로_frontier_에_닿지_않는_관계는_계약_오류입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(payload(), read(direction=TraversalDirection.OUTGOING))


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["current", "hop"])
async def test_과거_관계나_다른_홉의_관계를_현재_한_홉으로_받지_않습니다(fault: str) -> None:
    body = payload()
    body["data"]["relations"][0][fault] = False if fault == "current" else 2

    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(body, read())


@pytest.mark.asyncio
async def test_끝점이_빠진_관계는_계약_오류입니다() -> None:
    body = payload()
    del body["data"]["items"][1]

    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(body, read())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,code,failure",
    [
        (409, "PROJECT_KNOWLEDGE_CONFLICT", "CONFLICT"),
        (404, "NOT_FOUND", "NOT_FOUND"),
        (400, "BAD_REQUEST", "INVALID_REQUEST"),
    ],
)
async def test_판_존재_형식_순의_거절을_사유로_읽습니다(
    status: int, code: str, failure: str
) -> None:
    """spec 「전부 거절하는 자리」 — 409 는 목록부터 다시, 404 는 번호 다시 고르기, 400 은 인자 확인."""
    error = httpx.Response(status, json={"success": False, "data": None, "error": {"code": code}})

    with pytest.raises(KnowledgeReadError, match=failure):
        await expand(lambda _: error, read())
