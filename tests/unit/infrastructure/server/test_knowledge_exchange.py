import hashlib
import json
from pathlib import Path

import httpx
import pytest

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemRead,
    KnowledgeItemsRead,
    KnowledgePage,
    KnowledgeReader,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge

_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures/project_knowledge/exchanges.json"
_EXCHANGES = json.loads(_FIXTURE.read_text())["exchanges"]


def page(query, limit, after):
    size = int(query.get(limit, "50"))
    return (
        None
        if size == 0
        else KnowledgePage(
            parse_tsid(query[after]) if after in query else None,
            size,
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("exchange", _EXCHANGES, ids=lambda x: x["name"])
async def test_실제_서버_PG_HTTP_응답_바이트를_파일별_범위로_소비합니다(exchange):
    request_bytes = exchange["requestBody"].encode()
    response_bytes = exchange["responseBody"].encode()
    assert hashlib.sha256(request_bytes).hexdigest() == exchange["requestSha256"]
    assert hashlib.sha256(response_bytes).hexdigest() == exchange["responseSha256"]
    request = json.loads(request_bytes)
    query = request["query"]
    project = parse_tsid(request["path"].split("/")[4])
    reader = KnowledgeReader(parse_tsid(query["workspaceId"]), parse_tsid(query["requestedBy"]))
    version = int(query["approvalVersion"]) if "approvalVersion" in query else None
    expected_query = dict(query)
    if exchange["name"].startswith("list-"):
        expected_query.setdefault("limit", "50")
    elif exchange["name"].startswith("detail-"):
        expected_query.setdefault("relationLimit", "50")
        expected_query.setdefault("evidenceLimit", "50")
    calls = []

    def respond(actual):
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
                reader, KnowledgeItemsRead(project, version, page(query, "limit", "afterItemId"))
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
            result = await service.read_item(
                reader,
                KnowledgeItemRead(
                    project,
                    parse_tsid(request["path"].split("/")[-1]),
                    version,
                    page(query, "relationLimit", "afterRelationId"),
                    page(query, "evidenceLimit", "afterEvidenceId"),
                ),
            )
            assert result.approval_version == expected["approvalVersion"]
            assert str(result.item.reference.id) == expected["item"]["reference"]["itemId"]
            assert (result.relations is None) == (expected["relations"] is None)
            assert (result.evidence is None) == (expected["evidence"] is None)
            if result.relations is not None:
                assert [
                    (str(x.relation.id), x.current, x.relation.kind, x.relation.conditions)
                    for x in result.relations.items
                ] == [
                    (x["id"], x["current"], x["kind"], x["conditions"])
                    for x in expected["relations"]["items"]
                ]
                assert result.relations.more == expected["relations"]["hasMore"]
            if result.evidence is not None:
                assert [(str(x.id), x.text, x.original) for x in result.evidence.items] == [
                    (x["id"], x["text"], None) for x in expected["evidence"]["items"]
                ]
                assert result.evidence.more == expected["evidence"]["hasMore"]
        else:
            result = await service.read_summary(reader, project, version)
            assert result.project_id == project
            assert result.status == "FAILED" and result.stale is True
            assert result.generation.error == "MODEL_FAILED"
            assert result.generation.description_revision == result.description_revision == 1
            assert result.result.description_revision == 0
            assert result.result.statements[0].sources[0].revision == 0
    assert len(calls) == 1
