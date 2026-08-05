"""러너가 이슈 본문을 받는 자리입니다.

**여기서 지키는 것은 출력 형식입니다.** 셸이 `sed`로 파싱합니다 — `lib/flow.sh`의
`flow_issue_title`이 첫 줄에서 제목을 떼고, `bin/flow`의 `_parent_branch`가 `parent:`
줄에서 부모 키를 읽어 워크트리를 팔 기준 브랜치를 정합니다. 형식이 틀어지면 무인
실행이 엉뚱한 브랜치에서 갈라집니다.
"""

import io
import json
from contextlib import redirect_stdout
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from scripts.linear import Issue, LinearClient, LinearError, main

_NODE = {
    "id": "uuid-1",
    "identifier": "APP-356",
    "title": "LangGraph 계약 위반 정리",
    "description": "## 무엇이 문제인가\n\n본문입니다.",
    "priority": 2,
    "createdAt": "2026-07-30T06:12:17.605Z",
    "state": {"name": "Done"},
    "parent": {"identifier": "APP-350"},
}


def _client(payload: dict[str, Any]) -> LinearClient:
    """실물 Linear를 안 부릅니다. 키도 명시로 넘겨 `.env`를 안 읽습니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    return LinearClient(api_key="test-key", transport=httpx.MockTransport(handler))


def _ok(node: dict[str, Any] | None) -> dict[str, Any]:
    return {"data": {"issues": {"nodes": [node] if node else []}}}


def test_부모가_있으면_parent에_그_키가_담긴다() -> None:
    assert _client(_ok(_NODE)).show("APP-356").parent == "APP-350"


def test_부모가_없으면_parent가_빈_문자열이다() -> None:
    node = _NODE | {"parent": None}
    assert _client(_ok(node)).show("APP-356").parent == ""


def test_없는_이슈는_LinearError로_갈린다() -> None:
    with pytest.raises(LinearError, match="APP-999"):
        _client(_ok(None)).show("APP-999")


def test_GraphQL_에러는_LinearError로_갈린다() -> None:
    payload = {"errors": [{"message": "권한이 없습니다"}]}
    with pytest.raises(LinearError, match="권한이 없습니다"):
        _client(payload).show("APP-356")


def test_키가_없으면_부르기_전에_LinearError다() -> None:
    with pytest.raises(LinearError, match="LINEAR_API_KEY"):
        LinearClient(api_key="")


def test_쿼리가_parent를_달라고_한다() -> None:
    """서버가 안 주면 형식이 조용히 비어서, 요청하는 쪽을 고정합니다."""
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["query"])
        return httpx.Response(200, json=_ok(_NODE))

    LinearClient(api_key="k", transport=httpx.MockTransport(handler)).show("APP-356")
    assert "parent { identifier }" in sent[0]


def test_show의_첫_줄이_키와_상태와_제목이다() -> None:
    """`flow_issue_title`이 이 줄에서 제목을 뗍니다."""
    issue = Issue("i", "APP-356", "제목입니다", "본문", 2, "Done", "2026-07-30", "APP-350")
    assert _render(issue).splitlines()[0] == "APP-356 [Done] 제목입니다"


def test_show의_둘째_줄이_parent다() -> None:
    """`bin/flow`의 `_parent_branch`가 이 줄을 `sed`로 읽습니다."""
    issue = Issue("i", "APP-356", "제목", "본문", 2, "Done", "2026-07-30", "APP-350")
    assert _render(issue).splitlines()[1] == "parent: APP-350"


def test_부모가_없으면_parent_줄을_안_낸다() -> None:
    """빈 `parent:`를 내면 셸이 빈 문자열을 부모 키로 읽습니다."""
    issue = Issue("i", "APP-361", "제목", "본문", 2, "Canceled", "2026-07-30")
    assert "parent:" not in _render(issue)


def _render(issue: Issue) -> str:
    """`main`이 실제로 찍는 것을 그대로 받습니다."""
    buf = io.StringIO()
    with patch("scripts.linear.LinearClient") as cls:
        cls.return_value.show.return_value = issue
        with redirect_stdout(buf):
            main(["show", issue.identifier])
    return buf.getvalue()
