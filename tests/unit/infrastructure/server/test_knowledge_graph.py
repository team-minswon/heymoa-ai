"""APP-568 관계 조회 표본으로 어댑터가 요청과 응답의 일치만 보는지 봅니다.

`relations.json` 은 어댑터 경로를 끝까지 지나는 표본이고, `relations-contract-example.json` 은 서버
생성 계약(docs `openapi3-server.yml @ 4e8e35f`) 의 200 예시 원문이고 담당·기한만 서버 2-5 모양(`cc9e2e3`)으로
바꿨습니다. 업무가 아닌 항목은 `taskStatus`·`assignee`·`due` 가 null 로 실립니다 — 형제 조회와 같은 직렬화입니다."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansionDto,
    FrontierReadDto,
    GraphTraversalDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto, KnowledgeReadError
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.knowledge_graph import KnowledgeGraph
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.knowledge_graph import HttpKnowledgeGraph
from heymoa.infrastructure.server.schemas.knowledge_graph import KnowledgeGraphBody

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/knowledge_graph"
FIXTURE = FIXTURES / "relations.json"
CONTRACT_EXAMPLE = FIXTURES / "relations-contract-example.json"
PROJECT = parse_tsid("0HZX2K7M9Q4AE")
TASK = ApprovedReferenceDto(parse_tsid("0HZX2K7M9Q4AN"), 2)
DECISION = ApprovedReferenceDto(parse_tsid("0HZX2K7M9Q4AM"), 1)
ISSUE = ApprovedReferenceDto(parse_tsid("0HZX2K7M9Q4AQ"), 1)
READER = KnowledgeReaderDto(parse_tsid("0HZX2K7M9Q4AD"), parse_tsid("0HZX2K7M9Q4AC"))


def payload() -> dict[str, Any]:
    value: dict[str, Any] = json.loads(FIXTURE.read_text())
    return value


def read(
    frontier: tuple[ApprovedReferenceDto, ...] = (TASK,),
    direction: TraversalDirection = TraversalDirection.BOTH,
    version: int | None = 4,
) -> FrontierReadDto:
    return FrontierReadDto(PROJECT, version, frontier, direction, 50)


async def expand(
    respond: dict[str, Any] | Callable[[httpx.Request], httpx.Response],
    query: FrontierReadDto,
    calls: list[httpx.Request] | None = None,
) -> FrontierExpansionDto:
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


def test_서버_생성_계약의_예시_원문이_응답_모양에_그대로_맞습니다() -> None:
    """키 이름이 하나라도 다르면 여기서 먼저 깨집니다 — 표본이 손으로 쓴 것이라 계약과 갈릴 수 있습니다."""
    body = KnowledgeGraphBody.model_validate(json.loads(CONTRACT_EXAMPLE.read_text())["data"])

    assert (
        body.truncated,
        body.truncated_at_hop,
        body.relations[0].hop,
        [x.kind for x in body.items],
        body.items[1].task_status,
    ) == (True, 2, 1, [ProposalKind.ACTION_ITEM, ProposalKind.DECISION], None)


@pytest.mark.asyncio
async def test_표본의_관계와_양_끝점을_우리_값으로_옮깁니다() -> None:
    result = await expand(payload(), read())

    assert (
        {x.id for x in result.relations},
        {x.reference for x in result.endpoints},
        result.truncated,
    ) == (
        {parse_tsid("0K9GVJT2C4Q1Z"), parse_tsid("0K9GVJT2C4Q20")},
        {TASK, DECISION, ISSUE},
        False,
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
async def test_잘림은_나누지_않고_받은_만큼과_함께_그대로_올립니다() -> None:
    """서버는 이어 읽기 커서를 주지 않습니다. frontier 를 줄여 다시 읽을지는 예산을 세는 코어가
    정하므로 어댑터가 몰래 다시 부르지 않습니다 — 그러면 조회 예산이 호출 수만큼 곱해집니다."""
    body = payload()
    body["data"].update(truncated=True, truncatedAtHop=1)
    calls: list[httpx.Request] = []

    result = await expand(body, read((TASK, DECISION)), calls)

    assert (len(calls), result.truncated, len(result.relations)) == (1, True, 2)


@pytest.mark.asyncio
async def test_읽은_승인_버전이_요청과_다르면_충돌입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await expand(payload(), read(version=5))


@pytest.mark.asyncio
async def test_버전을_고정하지_않으면_승인_버전을_보내지_않고_받은_버전을_그대로_둡니다() -> None:
    calls: list[httpx.Request] = []

    result = await expand(payload(), read((TASK, DECISION), version=None), calls)

    assert ("approvalVersion" in calls[0].url.params, result.approval_version) == (False, 4)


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
async def test_끝점의_회의_라벨_담당에_회의_ID가_없으면_계약_오류입니다() -> None:
    body = payload()
    body["data"]["items"][0]["assignee"] = {"type": "SPEAKER_LABEL", "label": "S1"}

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
async def test_인자_승인_버전_존재_순의_거절을_사유로_읽습니다(
    status: int, code: str, failure: str
) -> None:
    """spec 「전부 거절하는 자리」(@ 6dbb23f) — 인자가 틀리면 400 이 판보다 먼저, 그다음 409 는 목록부터
    다시, 404 는 번호 다시 고르기. 어댑터는 순서를 모르고 코드만 사유로 옮깁니다."""
    error = httpx.Response(status, json={"success": False, "data": None, "error": {"code": code}})

    with pytest.raises(KnowledgeReadError, match=failure):
        await expand(lambda _: error, read())


SERVER_MAX_FRONTIER = 20
"""서버 application.yml `max-frontier` 입니다. 넘으면 400 `BAD_REQUEST` 로 거절합니다."""


@pytest.mark.asyncio
async def test_채팅_도구와_같은_조립은_넓은_frontier_를_서버_상한_안에서_나눠_읽습니다() -> None:
    """채팅 runner 가 엮는 그대로 운영 정책·HTTP 어댑터·코어를 묶고, 서버처럼 상한을 넘으면 거절합니다."""
    calls: list[httpx.Request] = []

    def server(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(request.url.params.get_list("itemId")) > SERVER_MAX_FRONTIER:
            error = {"code": "BAD_REQUEST"}
            return httpx.Response(400, json={"success": False, "data": None, "error": error})
        body = payload()
        body["data"].update(relations=[], items=[])
        return httpx.Response(200, json=body)

    start = tuple(ApprovedReferenceDto(Tsid(5000 + index), 1) for index in range(45))
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(server)
    ) as client:
        retriever = GraphRetriever(
            HttpKnowledgeGraph(client, "internal-test"), load_policies().knowledge_graph
        )
        await retriever.traverse(
            READER, GraphTraversalDto(PROJECT, 4, start, TraversalDirection.BOTH, 1)
        )

    assert [len(x.url.params.get_list("itemId")) for x in calls] == [20, 20, 5]


@pytest.mark.asyncio
async def test_버전을_고정하지_않으면_frontier_를_id_로_맞춰_오른_revision_의_관계도_받습니다() -> (
    None
):
    """색인은 할 일을 revision 1 로 알고 있지만 서버의 현재는 revision 2 입니다."""
    stale = ApprovedReferenceDto(TASK.id, 1)

    result = await expand(payload(), read((stale,), version=None))

    assert [str(x.id) for x in result.relations] == ["0K9GVJT2C4Q1Z", "0K9GVJT2C4Q20"]


@pytest.mark.asyncio
async def test_버전을_고정했으면_다른_revision_의_frontier_관계는_계약_오류입니다() -> None:
    with pytest.raises(KnowledgeReadError, match="INVALID_RESPONSE"):
        await expand(payload(), read((ApprovedReferenceDto(TASK.id, 1),)))
