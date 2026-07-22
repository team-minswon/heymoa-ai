"""callback wire 포맷이 계약과 맞는가. httpx MockTransport라 서버가 필요 없다."""

import json

import httpx
import pytest

from heymoa_ai.domain.entities.analysis import ActionItem, AnalysisResult, Insight
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier

URL = "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ"
RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items=(ActionItem(content="배포 스크립트 수정", assignee="민수"),),
    insights=(Insight(content="배포가 수동이다"),),
)


def capture() -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_구조가_markdown_문자열로_렌더돼서_나간다() -> None:
    """계약이 셋 다 문자열로 정했다. 구조는 우리 안에서만 산다."""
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


async def test_담당자가_없으면_이름을_붙이지_않는다() -> None:
    result = AnalysisResult(
        overview="",
        action_items=(ActionItem(content="문서 갱신"), ActionItem(content="배포", assignee="민수")),
    )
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


async def test_server가_500을_주면_예외가_난다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)
