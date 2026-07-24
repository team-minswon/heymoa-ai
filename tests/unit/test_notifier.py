"""callback wire 포맷이 계약과 맞는가. httpx MockTransport라 서버가 필요 없습니다."""

import json

import httpx
import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.context_client import HEADER
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier

URL = "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ"
TOKEN = "shared-secret"  # noqa: S105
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
        await HttpNotifier(client, TOKEN).succeeded(URL, "01JABCDEFGHIJ", RESULT)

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
        await HttpNotifier(client, TOKEN).succeeded(URL, "01JABCDEFGHIJ", result)

    assert json.loads(seen[0].content)["actionItems"] == "- 문서 갱신\n- 민수: 배포"


async def test_항목이_없으면_빈_문자열이다() -> None:
    """계약이 빈 배열이 아니라 빈 문자열로 정했습니다."""
    client, seen = capture()
    async with client:
        await HttpNotifier(client, TOKEN).succeeded(
            URL, "01JABCDEFGHIJ", AnalysisResult(overview="개요")
        )

    body = json.loads(seen[0].content)
    assert body["actionItems"] == ""
    assert body["insights"] == ""


async def test_실패_callback은_코드와_메시지를_보낸다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client, TOKEN).failed(URL, "01JABCDEFGHIJ", "LLM_PROVIDER_ERROR", "429")

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "FAILED",
        "error": {"code": "LLM_PROVIDER_ERROR", "message": "429"},
    }


async def test_callback_url로_POST한다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client, TOKEN).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert seen[0].method == "POST"
    assert str(seen[0].url) == URL


async def test_callback에_내부_토큰을_실어_보낸다() -> None:
    """**헤더가 없으면 server가 401을 주고 분석 결과가 저장되지 않습니다.**

    조회 API 두 경로는 이미 싣고 있었는데 callback만 무방비였습니다 — 인증 없이
    분석 결과를 위조할 수 있었습니다.
    """
    client, seen = capture()
    async with client:
        await HttpNotifier(client, TOKEN).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert seen[0].headers[HEADER] == TOKEN


async def test_실패_callback에도_토큰을_싣는다() -> None:
    """실패 callback도 `/internal` 경로라 헤더가 없으면 401입니다."""
    client, seen = capture()
    async with client:
        await HttpNotifier(client, TOKEN).failed(URL, "01JABCDEFGHIJ", "TIMEOUT", "느림")

    assert seen[0].headers[HEADER] == TOKEN


async def test_server가_500을_주면_예외가_난다() -> None:
    """재시도하지 않습니다. server 워치독이 재요청하면 멱등성 캐시가 다시 보냅니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client, TOKEN).succeeded(URL, "01JABCDEFGHIJ", RESULT)
