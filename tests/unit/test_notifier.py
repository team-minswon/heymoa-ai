"""callback wire 포맷이 계약과 맞는가. httpx MockTransport라 서버가 필요 없다."""

import json

import httpx
import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier

URL = "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ"
RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정",
    insights="- 배포가 수동이다",
)


def capture() -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_결과_셋이_그대로_실려_나간다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "SUCCEEDED",
        "overview": "이번 회의는 배포 개선을 다뤘다.",
        "actionItems": "- 민수: 배포 스크립트 수정",
        "insights": "- 배포가 수동이다",
    }


async def test_여러_줄_markdown이_그대로_간다() -> None:
    result = AnalysisResult(overview="", action_items="- 문서 갱신\n- 민수: 배포")
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", result)

    assert json.loads(seen[0].content)["actionItems"] == "- 문서 갱신\n- 민수: 배포"


async def test_항목이_없으면_빈_문자열이다() -> None:
    """계약이 빈 배열이 아니라 빈 문자열로 정했다."""
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", AnalysisResult(overview="개요"))

    body = json.loads(seen[0].content)
    assert body["actionItems"] == ""
    assert body["insights"] == ""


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


async def test_500이면_다시_보내고_그래도_안_되면_예외를_낸다() -> None:
    """server 워치독이 결국 복구하지만 10분 걸린다. 짧은 재시도로 그걸 피한다."""
    tries = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal tries
        tries += 1
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert tries == 3


async def test_일시적_실패_뒤_성공하면_예외가_안_난다() -> None:
    tries = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal tries
        tries += 1
        return httpx.Response(503) if tries == 1 else httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert tries == 2


async def test_400이면_다시_보내지_않는다() -> None:
    """payload가 틀린 것이라 같은 걸 또 보내봐야 같은 답이 온다."""
    tries = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal tries
        tries += 1
        return httpx.Response(400)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert tries == 1
