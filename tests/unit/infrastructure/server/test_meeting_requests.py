"""server 에 회의 분석 요청 본문을 되묻습니다 (APP-751)."""

from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.meeting_requests import HttpMeetingAnalysisRequests

PARSED: Any = object()
BODY = {"requestId": "0000000000001", "inputs": {"transcript": "비밀"}}


def _requests(
    status: int, seen: list[httpx.Request]
) -> tuple[HttpMeetingAnalysisRequests, list[Any]]:
    parsed: list[Mapping[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=BODY if status == 200 else {"code": "X"})

    def parse(body: Mapping[str, Any]) -> Any:
        parsed.append(body)
        return PARSED

    client = httpx.AsyncClient(
        base_url="https://server.test",
        transport=httpx.MockTransport(handle),
        headers={INTERNAL_TOKEN_HEADER: "token"},
    )
    return HttpMeetingAnalysisRequests(client, parse), parsed


async def test_내부_토큰으로_GET_해서_본문을_요청으로_읽습니다() -> None:
    seen: list[httpx.Request] = []
    requests, parsed = _requests(200, seen)

    assert await requests.fetch(Tsid(1)) is PARSED

    [request] = seen
    assert (request.method, request.url.path) == (
        "GET",
        "/internal/v1/meeting-analyses/0000000000001",
    )
    assert request.headers[INTERNAL_TOKEN_HEADER] == "token"
    assert parsed == [BODY]


async def test_404_는_요청이나_노트가_사라진_것입니다() -> None:
    requests, parsed = _requests(404, [])

    assert await requests.fetch(Tsid(1)) is None
    assert parsed == []


async def test_다른_실패는_올립니다() -> None:
    requests, _ = _requests(503, [])

    with pytest.raises(httpx.HTTPStatusError):
        await requests.fetch(Tsid(1))
