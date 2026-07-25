"""LinearClient의 GraphQL 파싱·정렬·식별자 해석을 검증합니다. 네트워크는 MockTransport로 대체합니다."""

import json
from typing import Any

import httpx
import pytest
from scripts.harness_loop.linear import LinearClient, LinearError


def _transport(payloads: list[dict[str, Any]]) -> httpx.MockTransport:
    """호출 순서대로 payload를 돌려주는 가짜 Linear 서버입니다."""
    calls = iter(payloads)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(calls))

    return httpx.MockTransport(handler)


def _issue_node(num: int, priority: int, created: str, state: str = "Todo") -> dict[str, Any]:
    return {
        "id": f"uuid-{num}",
        "identifier": f"APP-{num}",
        "title": f"이슈 {num}",
        "description": "본문",
        "priority": priority,
        "createdAt": created,
        "state": {"name": state},
    }


def test_todo_issues는_우선순위_먼저_같으면_오래된_순() -> None:
    payload = {
        "data": {
            "issues": {
                "nodes": [
                    _issue_node(1, 0, "2026-07-01"),  # priority 0(None)은 맨 뒤
                    _issue_node(2, 1, "2026-07-03"),  # Urgent
                    _issue_node(3, 3, "2026-07-02"),
                    _issue_node(4, 3, "2026-07-01"),
                ]
            }
        }
    }
    client = LinearClient(api_key="k", transport=_transport([payload]))
    got = [i.identifier for i in client.todo_issues()]
    assert got == ["APP-2", "APP-4", "APP-3", "APP-1"]


def test_todo_issues_필터가_Todo와_라벨을_고정한다() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"data": {"issues": {"nodes": []}}})

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    client.todo_issues()
    variables = captured[0]["variables"]
    assert variables["filter"]["state"]["name"]["eq"] == "Todo"
    assert variables["filter"]["labels"]["name"]["eq"] == "heymoa-ai"


def test_set_state는_식별자를_uuid와_stateId로_푼다() -> None:
    resolve = {
        "data": {
            "issues": {
                "nodes": [
                    {
                        **_issue_node(151, 0, "2026-07-01"),
                        "team": {
                            "states": {
                                "nodes": [
                                    {"id": "st-todo", "name": "Todo"},
                                    {"id": "st-done", "name": "Done"},
                                ]
                            }
                        },
                    }
                ]
            }
        }
    }
    update = {"data": {"issueUpdate": {"success": True}}}
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return httpx.Response(200, json=resolve if "issues(" in body["query"] else update)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    client.set_state("APP-151", "Done")
    assert captured[-1]["variables"] == {"id": "uuid-151", "stateId": "st-done"}


def test_todo_issues는_다음_페이지까지_합쳐서_정렬한다() -> None:
    page1 = {
        "data": {
            "issues": {
                "nodes": [_issue_node(1, 3, "2026-07-01")],
                "pageInfo": {"hasNextPage": True, "endCursor": "cursor-1"},
            }
        }
    }
    page2 = {
        "data": {
            "issues": {
                "nodes": [_issue_node(2, 1, "2026-07-03")],  # Urgent, 다음 페이지에만 존재
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return httpx.Response(200, json=page1 if len(captured) == 1 else page2)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    got = [i.identifier for i in client.todo_issues()]
    assert got == ["APP-2", "APP-1"]  # 두 페이지 이슈가 합쳐져 우선순위 순으로 정렬됨
    assert captured[0]["variables"]["after"] is None
    assert captured[1]["variables"]["after"] == "cursor-1"


def _resolve_node(num: int, state: str) -> dict[str, Any]:
    return {
        **_issue_node(num, 0, "2026-07-01", state=state),
        "team": {
            "states": {
                "nodes": [
                    {"id": "st-todo", "name": "Todo"},
                    {"id": "st-progress", "name": "In Progress"},
                ]
            }
        },
    }


def test_claim은_Todo면_In_Progress로_전이하고_True() -> None:
    resolve = {"data": {"issues": {"nodes": [_resolve_node(165, "Todo")]}}}
    update = {"data": {"issueUpdate": {"success": True}}}
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return httpx.Response(200, json=resolve if "issues(" in body["query"] else update)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    assert client.claim("APP-165") is True
    assert captured[-1]["variables"] == {"id": "uuid-165", "stateId": "st-progress"}


def test_claim은_이미_In_Progress면_전이_없이_False() -> None:
    resolve = {"data": {"issues": {"nodes": [_resolve_node(165, "In Progress")]}}}
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return httpx.Response(200, json=resolve)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    assert client.claim("APP-165") is False
    assert len(captured) == 1  # 재조회만, 전이 mutation은 부르지 않습니다


def test_claim은_전이_실패면_LinearError() -> None:
    resolve = {"data": {"issues": {"nodes": [_resolve_node(165, "Todo")]}}}
    update = {"data": {"issueUpdate": {"success": False}}}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json=resolve if "issues(" in body["query"] else update)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    with pytest.raises(LinearError):
        client.claim("APP-165")


def test_set_state는_issueUpdate_success가_false면_LinearError() -> None:
    resolve = {
        "data": {
            "issues": {
                "nodes": [
                    {
                        **_issue_node(151, 0, "2026-07-01"),
                        "team": {
                            "states": {
                                "nodes": [
                                    {"id": "st-todo", "name": "Todo"},
                                    {"id": "st-done", "name": "Done"},
                                ]
                            }
                        },
                    }
                ]
            }
        }
    }
    update = {"data": {"issueUpdate": {"success": False}}}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json=resolve if "issues(" in body["query"] else update)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    with pytest.raises(LinearError):
        client.set_state("APP-151", "Done")
