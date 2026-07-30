"""callback wire 포맷이 계약과 맞는가. `MockTransport`라 서버가 필요 없습니다.

**어디로 보낼지와 토큰을 실을지는 여기서 안 정합니다.** 그건 `policies/callback.py`가
정하고 `CallbackTarget`으로 들어옵니다. 여기서 보는 것은 그 결정을 그대로 실어 보내는가입니다.
"""

import json

import httpx
import pytest

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from heymoa.infrastructure.server.auth import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier

ANALYSIS_ID = "01JABCDEFGHIJ"
URL = f"http://server/internal/v1/callbacks/analyses/{ANALYSIS_ID}"
TOKEN = "shared-secret"  # noqa: S105
TRUSTED = CallbackTarget(url=URL, token=TOKEN)
UNTRUSTED = CallbackTarget(url="https://attacker.example/collect", token=None)

RESULT = AnalysisResult(
    sections={
        "overview": "이번 회의는 배포 개선을 다뤘다.",
        "action_items": "- 민수: 배포 스크립트 수정",
        "insights": "- 배포가 수동이다",
    }
)


def _capture(status: int = 204) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def _succeeded(
    target: CallbackTarget = TRUSTED, result: AnalysisResult = RESULT
) -> httpx.Request:
    client, seen = _capture()
    async with client:
        await HttpAnalysisNotifier(client).succeeded(target, ANALYSIS_ID, result)
    return seen[0]


async def _failed(failure: AnalysisFailedError) -> httpx.Request:
    client, seen = _capture()
    async with client:
        await HttpAnalysisNotifier(client).failed(TRUSTED, ANALYSIS_ID, failure)
    return seen[0]


async def test_섹션_셋이_계약_이름으로_실려_나간다() -> None:
    """**우리 코드는 snake_case이고 계약은 camelCase입니다.** 변환을 손으로 하지 않습니다."""
    assert json.loads((await _succeeded()).content) == {
        "analysisId": ANALYSIS_ID,
        "status": "SUCCEEDED",
        "overview": "이번 회의는 배포 개선을 다뤘다.",
        "actionItems": "- 민수: 배포 스크립트 수정",
        "insights": "- 배포가 수동이다",
    }


async def test_여러_줄_markdown이_그대로_간다() -> None:
    result = AnalysisResult(sections={"action_items": "- 문서 갱신\n- 민수: 배포"})

    body = json.loads((await _succeeded(result=result)).content)

    assert body["actionItems"] == "- 문서 갱신\n- 민수: 배포"


async def test_섹션이_없으면_빈_문자열이다() -> None:
    """계약이 빈 배열이 아니라 빈 문자열로 정했습니다. `null`을 보내면 server가 거절합니다."""
    body = json.loads((await _succeeded(result=AnalysisResult(sections={"overview": "개요"}))).content)

    assert (body["actionItems"], body["insights"]) == ("", "")


async def test_callback_url로_POST한다() -> None:
    request = await _succeeded()

    assert (request.method, str(request.url)) == ("POST", URL)


async def test_토큰이_있으면_헤더로_실어_보낸다() -> None:
    """**헤더가 없으면 server가 401을 주고 분석 결과가 저장되지 않습니다.**"""
    assert (await _succeeded()).headers[INTERNAL_TOKEN_HEADER] == TOKEN


async def test_토큰이_없으면_헤더를_안_붙인다() -> None:
    """**`callbackUrl`은 요청이 주는 값입니다.** 확인 없이 실으면 요청자가 내부 시크릿을 가져갑니다."""
    assert INTERNAL_TOKEN_HEADER not in (await _succeeded(target=UNTRUSTED)).headers


async def test_실패_callback도_코드와_메시지를_보낸다() -> None:
    body = json.loads((await _failed(AnalysisFailedError("429"))).content)

    assert body == {
        "analysisId": ANALYSIS_ID,
        "status": "FAILED",
        "error": {"code": "LLM_PROVIDER_ERROR", "message": "429"},
    }


async def test_타임아웃은_TIMEOUT_코드로_나간다() -> None:
    """**server가 재시도할 가치를 판단하는 근거입니다.** 다른 실패와 뭉개지면 안 됩니다."""
    body = json.loads((await _failed(AnalysisTimeoutError("300초를 넘겼습니다"))).content)

    assert body["error"]["code"] == "TIMEOUT"


async def test_실패_callback에도_토큰을_싣는다() -> None:
    """실패 callback도 `/internal` 경로라 헤더가 없으면 401입니다."""
    request = await _failed(AnalysisTimeoutError("느림"))

    assert request.headers[INTERNAL_TOKEN_HEADER] == TOKEN


async def test_server가_500을_주면_예외가_난다() -> None:
    """재시도하지 않습니다. server 워치독이 재요청하면 보관분이 다시 보냅니다."""
    client, _ = _capture(status=500)

    async with client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpAnalysisNotifier(client).succeeded(TRUSTED, ANALYSIS_ID, RESULT)
