"""랩에서 외부 쓰기 요청이 나가지 않는지 검사합니다."""

from collections.abc import Callable

import httpx
import pytest
from langchain_core.tools import BaseTool

from heymoa.infrastructure.tools import github
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.linear.issues import (
    build_create_issue,
    build_search_issues,
    build_update_issue,
)
from tests.unit.infrastructure.tools.harness import replies, run
from tests.unit.infrastructure.tools.linear.bodies import SEARCH_BODY


def _unexpected_request(_: httpx.Request) -> httpx.Response:
    raise AssertionError("외부 쓰기 요청이 나갔습니다")


@pytest.mark.parametrize(
    ("build", "args"),
    [
        (build_create_issue, {"team_id": "T1", "title": "제목"}),
        (build_update_issue, {"issue_id": "I1"}),
        (github.build_create_issue, {"repo": "team/repo", "title": "제목"}),
    ],
)
async def test_랩에서는_세_쓰기_도구가_요청을_보내지_않는다(
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[ToolDeps], BaseTool],
    args: dict[str, str],
) -> None:
    monkeypatch.setenv("EXTERNAL_WRITES_ENABLED", "false")

    result = await run(build, _unexpected_request, **args)

    assert result.failed
    assert "바깥 서비스에 쓰지 않습니다" in result.text


async def test_랩에서도_읽기_도구는_동작한다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTERNAL_WRITES_ENABLED", "false")

    result = await run(build_search_issues, replies(SEARCH_BODY), term="제목")

    assert not result.failed


async def test_명시적으로_켜면_쓰기를_보낸다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTERNAL_WRITES_ENABLED", "true")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            201, json={"number": 7, "html_url": "https://github.com/team/repo/issues/7"}
        )

    result = await run(github.build_create_issue, handler, repo="team/repo", title="제목")

    assert not result.failed
    assert len(requests) == 1
