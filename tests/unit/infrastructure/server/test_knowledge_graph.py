"""가정 계약(APP-563 checkpoint 전)의 표본으로 어댑터가 요청과 응답의 일치만 보는지 봅니다.

표본은 서버 export 원문이 아니라 손으로 쓴 것입니다. checkpoint 가 나오면 표본을 원문으로
바꾸고 이 검사를 다시 돌립니다.
"""

import json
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
    body: dict[str, Any], query: FrontierRead, calls: list[httpx.Request] | None = None
) -> FrontierExpansion:
    def respond(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        return httpx.Response(200, json=body)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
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
async def test_frontier_와_방향과_페이지를_요청_인자로_보냅니다() -> None:
    calls: list[httpx.Request] = []

    await expand(payload(), read(), calls)

    params = calls[0].url.params
    assert (
        calls[0].url.path,
        params.get_list("itemIds"),
        params.get_list("itemRevisions"),
        params["direction"],
        params["approvalVersion"],
        params["limit"],
    ) == (
        f"/internal/v1/projects/{PROJECT}/knowledge/relations",
        ["0HZX2K7M9Q4AN"],
        ["2"],
        "BOTH",
        "4",
        "50",
    )


@pytest.mark.asyncio
async def test_읽은_판이_요청과_다르면_충돌입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await expand(payload(), read(version=5))


@pytest.mark.asyncio
async def test_관계가_가리키지_않는_끝점은_걸러서_넘깁니다() -> None:
    body = payload()
    stray = dict(body["data"]["endpoints"][1])
    stray["reference"] = {"itemId": "0HZX2K7M9Q4AR", "revision": 1, "type": "APPROVED"}
    body["data"]["endpoints"].append(stray)

    result = await expand(body, read())

    assert {x.reference for x in result.endpoints} == {TASK, DECISION, ISSUE}


@pytest.mark.asyncio
async def test_요청_방향으로_frontier_에_닿지_않는_관계는_계약_오류입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(payload(), read(direction=TraversalDirection.OUTGOING))


@pytest.mark.asyncio
async def test_과거_관계를_현재_그래프로_받지_않습니다() -> None:
    body = payload()
    body["data"]["relations"]["items"][0]["current"] = False

    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(body, read())


@pytest.mark.asyncio
async def test_끝점이_빠진_관계는_계약_오류입니다() -> None:
    body = payload()
    del body["data"]["endpoints"][1]

    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(body, read())
