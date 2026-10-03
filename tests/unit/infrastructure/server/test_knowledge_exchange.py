import hashlib
import json
from pathlib import Path

import httpx
import pytest

from heymoa.application.dto.project_analysis.summary import DescriptionSourceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemReadDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge

_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge/exchanges.json"
_EXCHANGES = json.loads(_FIXTURE.read_text())["exchanges"]


def page(query: dict[str, str], limit: str, after: str) -> KnowledgePageDto | None:
    size = int(query.get(limit, "50"))
    return (
        None
        if size == 0
        else KnowledgePageDto(
            parse_tsid(query[after]) if after in query else None,
            size,
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("exchange", _EXCHANGES, ids=lambda x: x["name"])
async def test_실제_서버_PG_HTTP_응답_바이트를_파일별_범위로_소비합니다(
    exchange: dict[str, str],
) -> None:
    request_bytes = exchange["requestBody"].encode()
    response_bytes = exchange["responseBody"].encode()
    assert hashlib.sha256(request_bytes).hexdigest() == exchange["requestSha256"]
    assert hashlib.sha256(response_bytes).hexdigest() == exchange["responseSha256"]
    request = json.loads(request_bytes)
    query = request["query"]
    project = parse_tsid(request["path"].split("/")[4])
    reader = KnowledgeReaderDto(parse_tsid(query["workspaceId"]), parse_tsid(query["requestedBy"]))
    version = int(query["approvalVersion"]) if "approvalVersion" in query else None
    expected_query = dict(query)
    if exchange["name"].startswith("list-"):
        expected_query.setdefault("limit", "50")
    elif exchange["name"].startswith("detail-"):
        expected_query.setdefault("relationLimit", "50")
        expected_query.setdefault("evidenceLimit", "50")
    calls: list[httpx.Request] = []

    def respond(actual: httpx.Request) -> httpx.Response:
        calls.append(actual)
        assert actual.method == request["method"]
        assert actual.url.path == request["path"]
        assert dict(actual.url.params) == expected_query
        return httpx.Response(request["status"], content=response_bytes)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        service = HttpProjectKnowledge(client, "exchange-test")
        expected = json.loads(response_bytes)["data"]
        if exchange["name"].startswith("list-"):
            result = await service.read_items(
                reader,
                KnowledgeItemsReadDto(
                    project,
                    version,
                    KnowledgePageDto(
                        parse_tsid(query["afterItemId"]) if "afterItemId" in query else None,
                        int(query.get("limit", "50")),
                    ),
                ),
            )
            assert result.approval_version == expected["approvalVersion"]
            assert [str(x.reference.id) for x in result.page.items] == [
                x["reference"]["itemId"] for x in expected["items"]
            ]
            assert result.page.more == expected["hasMore"]
            assert (str(result.page.after) if result.page.after else None) == expected[
                "nextAfterId"
            ]
        elif exchange["name"].startswith("detail-"):
            detail = await service.read_item(
                reader,
                KnowledgeItemReadDto(
                    project,
                    parse_tsid(request["path"].split("/")[-1]),
                    version,
                    page(query, "relationLimit", "afterRelationId"),
                    page(query, "evidenceLimit", "afterEvidenceId"),
                ),
            )
            assert detail.approval_version == expected["approvalVersion"]
            assert str(detail.item.reference.id) == expected["item"]["reference"]["itemId"]
            assert (detail.relations is None) == (expected["relations"] is None)
            assert (detail.evidence is None) == (expected["evidence"] is None)
            if detail.relations is not None:
                assert [
                    (str(x.relation.id), x.current, x.relation.kind, x.relation.conditions)
                    for x in detail.relations.items
                ] == [
                    (x["id"], x["current"], x["kind"], x["conditions"])
                    for x in expected["relations"]["items"]
                ]
                assert detail.relations.more == expected["relations"]["hasMore"]
            if detail.evidence is not None:
                assert [(str(x.id), x.text, x.original) for x in detail.evidence.items] == [
                    (x["id"], x["text"], None) for x in expected["evidence"]["items"]
                ]
                assert detail.evidence.more == expected["evidence"]["hasMore"]
        else:
            summary = await service.read_summary(reader, project, version)
            assert summary.project_id == project
            assert summary.status == "FAILED" and summary.stale is True
            assert summary.generation is not None and summary.result is not None
            assert summary.generation.error == "MODEL_FAILED"
            assert summary.generation.description_revision == summary.description_revision == 1
            assert summary.result.description_revision == 0
            source = summary.result.statements[0].sources[0]
            assert isinstance(source, DescriptionSourceDto) and source.revision == 0
    assert len(calls) == 1
