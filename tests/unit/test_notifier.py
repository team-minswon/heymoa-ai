"""callback wire 포맷이 계약과 맞는가. httpx MockTransport라 서버가 필요 없다."""

import json

import httpx
import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier

URL = "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ"
RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="")


def capture() -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_성공_callback은_markdown_문자열_셋을_보낸다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "SUCCEEDED",
        "overview": "# 개요",
        "actionItems": "- 배포",
        "insights": "",
    }


async def test_실패_callback은_코드와_메시지를_보낸다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).failed(URL, "01JABCDEFGHIJ", "LLM_PROVIDER_ERROR", "429")

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "FAILED",
        "error": {"code": "LLM_PROVIDER_ERROR", "message": "429"},
    }


async def test_callback_url로_POST한다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert seen[0].method == "POST"
    assert str(seen[0].url) == URL


async def test_server가_500을_주면_예외가_난다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)
