"""server 에 프로젝트 분석 요청 본문을 되묻습니다 (APP-786)."""

import logging
from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.project_requests import HttpProjectAnalysisRequests

PARSED: Any = object()
BODY = {"requestId": "0000000000001", "inputs": {"transcript": "비밀 설명"}}


def _error(code: str) -> dict[str, Any]:
    return {"success": False, "data": None, "error": {"code": code, "message": "비밀 설명"}}


def _requests(
    response: httpx.Response, seen: list[httpx.Request] | None = None
) -> tuple[HttpProjectAnalysisRequests, list[Any]]:
    parsed: list[Mapping[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response

    def parse(body: Mapping[str, Any]) -> Any:
        parsed.append(body)
        return PARSED

    client = httpx.AsyncClient(
        base_url="https://server.test",
        transport=httpx.MockTransport(handle),
        headers={INTERNAL_TOKEN_HEADER: "token"},
    )
    return HttpProjectAnalysisRequests(client, parse), parsed


async def test_내부_토큰으로_GET_해서_본문을_요청으로_읽습니다() -> None:
    seen: list[httpx.Request] = []
    requests, parsed = _requests(httpx.Response(200, json=BODY), seen)

    assert await requests.fetch(Tsid(1)) is PARSED

    [request] = seen
    assert (request.method, request.url.path) == (
        "GET",
        "/internal/v1/project-analyses/0000000000001",
    )
    assert request.headers[INTERNAL_TOKEN_HEADER] == "token"
    assert parsed == [BODY]


async def test_요청_없음_코드의_404_만_사라지거나_밀린_요청입니다() -> None:
    requests, parsed = _requests(
        httpx.Response(404, json=_error("PROJECT_ANALYSIS_REQUEST_NOT_FOUND"))
    )

    assert await requests.fetch(Tsid(1)) is None
    assert parsed == []


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json=_error("NOT_FOUND")),
        httpx.Response(404, text="<html>Not Found</html>"),
        httpx.Response(404),
        httpx.Response(404, json={"error": None}),
    ],
    ids=["다른_코드", "HTML", "빈_본문", "모양이_다름"],
)
async def test_경로_없음_같은_다른_404_는_다시_받게_올립니다(
    response: httpx.Response, caplog: Any
) -> None:
    """롤링 배포 중 옛 server 태스크는 이 경로가 없어 일반 404 를 줍니다. 버리면 요청이 조용히 사라집니다."""
    requests, _ = _requests(response)

    with caplog.at_level(logging.WARNING), pytest.raises(httpx.HTTPStatusError):
        await requests.fetch(Tsid(1))

    [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "status=404" in record.getMessage()
    assert "비밀" not in caplog.text and "html" not in caplog.text.lower()


async def test_다른_실패는_올립니다() -> None:
    requests, _ = _requests(httpx.Response(503, json=_error("X")))

    with pytest.raises(httpx.HTTPStatusError):
        await requests.fetch(Tsid(1))
