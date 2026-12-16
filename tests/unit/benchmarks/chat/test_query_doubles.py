"""채팅 대역이 제품이 부르는 조회 경로(`/internal/v2/…/query/*`)를 모두 계약 모양으로 답하는지입니다."""

import re
from typing import Any

import httpx
import jsonschema  # type: ignore[import-untyped]
import pytest

from benchmarks.chat.cases import ChatCase, build_case
from benchmarks.chat.runtime.doubles import AGENT_READ_ROUTES, context_transport
from benchmarks.chat.runtime.queries import QUERY_ROUTES
from heymoa.infrastructure.tools.heymoa import READ_OPERATIONS
from tests.contracts import read_contract
from tests.unit.infrastructure.server.test_server_contract import contract_path

_PROJECT = "0000000000201"
_NOTE = "0000000000101"
_ITEM = {
    "reference": {"type": "APPROVED", "itemId": "0001700000001", "revision": 1},
    "kind": "DECISION",
    "content": "배포는 금요일에 합니다.",
    "current": True,
    "taskStatus": None,
    "assignee": None,
    "due": None,
    "evidence": ["0006605010001"],
}
_NEXT = _ITEM | {"reference": {"type": "APPROVED", "itemId": "0001700000002", "revision": 1}}
_RELATION = {
    "id": "0001700000100",
    "current": True,
    "source": _ITEM["reference"],
    "target": _NEXT["reference"],
    "kind": "REPLACES",
    "label": "대체",
    "definitionVersion": 1,
    "reason": "바꿨습니다.",
    "conditions": None,
    "evidence": [],
    "hop": 1,
}
_REVISION = {
    "proposalId": "0000065050101",
    "revision": 1,
    "kind": "DECISION",
    "status": "OPEN",
    "closeReason": None,
    "content": "배포는 금요일에 합니다.",
    "createdSequence": 1,
    "citations": [{"segmentId": "0006605010001", "sequence": 1, "role": "SUPPORTS"}],
}
_IDS = {
    "projectId": _PROJECT,
    "itemId": "0001700000001",
    "noteId": _NOTE,
    "sourceNoteId": _NOTE,
    "agendaId": "0000000000301",
    "proposalId": "0000065050101",
}
_PARAMS = {"requestedBy": "0000000000901", "turnId": "0000000000902", "itemIds": "0001700000001"}


def _case() -> ChatCase:
    recorded = {"approvalVersion": 7, "items": [_ITEM, _NEXT], "hasMore": False}
    return build_case(
        {
            "name": "c",
            "why": "w",
            "profile": "workspace",
            "turns": [],
            "knowledge": [
                {"path": "items", "projectId": _PROJECT, "query": {}, "data": recorded},
                {
                    "path": "relations",
                    "projectId": _PROJECT,
                    "query": {},
                    "data": recorded | {"relations": [_RELATION], "truncated": False},
                },
            ],
            "note_bodies": {_NOTE: {"title": "t", "transcript": ["지호: 금요일에 배포합니다."]}},
            "proposal_changes": {_NOTE: [{"cursor": "1", "revisions": [_REVISION]}]},
        }
    )


def _get(route: str) -> httpx.Response:
    path = re.sub(r"\{(\w+)\}", lambda found: _IDS[found.group(1)], route)
    transport = context_transport(_case(), [], line_interval_ms=30000)
    with httpx.Client(transport=transport, base_url="http://server") as client:
        return client.get(path, params=_PARAMS)


def _nullable(schema: Any) -> Any:
    """OpenAPI 3.0 의 `nullable` 을 JSON Schema 의 null 허용으로 바꿉니다."""
    if isinstance(schema, list):
        return [_nullable(each) for each in schema]
    if not isinstance(schema, dict):
        return schema
    converted = {key: _nullable(value) for key, value in schema.items() if key != "nullable"}
    if schema.get("nullable") is True:
        return {"anyOf": [converted, {"type": "null"}]}
    return converted


def _response_schema(route: str) -> dict[str, Any]:
    contract = read_contract("contracts/specs/openapi3-server.yml")
    content = contract["paths"][route]["get"]["responses"]["200"]["content"]
    return {
        "allOf": [content["application/json"]["schema"]],
        "components": _nullable(contract["components"]),
    }


def test_제품이_부르는_읽기_경로는_대역이_모두_답한다() -> None:
    called = {contract_path(each.path) for each in READ_OPERATIONS}

    assert called - set(AGENT_READ_ROUTES) - set(QUERY_ROUTES) == set()


@pytest.mark.parametrize("route", QUERY_ROUTES)
def test_조회_경로는_계약의_GET_이다(route: str) -> None:
    paths = read_contract("contracts/specs/openapi3-server.yml")["paths"]

    assert "get" in paths.get(route, {})


@pytest.mark.parametrize("route", [r for r in QUERY_ROUTES if not r.endswith("{agendaId}")])
def test_조회_대역의_응답은_계약_모양이다(route: str) -> None:
    jsonschema.validate(_get(route).json(), _response_schema(route))


def test_승인_항목_상세의_대역은_케이스에_없는_항목이면_NOT_FOUND_다() -> None:
    missing = _IDS | {"itemId": "0001700000009"}
    path = "/internal/v2/projects/{projectId}/query/knowledge/{itemId}"
    filled = re.sub(r"\{(\w+)\}", lambda found: missing[found.group(1)], path)
    transport = context_transport(_case(), [], line_interval_ms=30000)
    with httpx.Client(transport=transport, base_url="http://server") as client:
        assert client.get(filled, params=_PARAMS).status_code == 404


def test_관계_조회_대역은_녹음된_관계를_시작_항목에서_따라간다() -> None:
    data = _get("/internal/v2/projects/{projectId}/query/knowledge-relations").json()["data"]

    assert [each["id"] for each in data["relations"]] == ["0001700000100"]


def test_회의_검토_요약_대역은_계약_모양이다() -> None:
    route = "/internal/v1/notes/{noteId}/meeting-review/summary"

    jsonschema.validate(_get(route).json(), _response_schema(route))
