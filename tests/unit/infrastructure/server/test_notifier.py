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
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.notifier import HttpAnalysisNotifier
from tests.factories.transcripts import RESULT, items, result

ANALYSIS_ID = "0K9GVJT2C4Q1Z"
URL = f"http://server/internal/v1/callbacks/analyses/{ANALYSIS_ID}"
TOKEN = "shared-secret"  # noqa: S105
TRUSTED = CallbackTarget(url=URL, token=TOKEN)
UNTRUSTED = CallbackTarget(url="https://attacker.example/collect", token=None)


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
        await HttpAnalysisNotifier(client).notify_succeeded(target, ANALYSIS_ID, result)
    return seen[0]


async def _failed(failure: AnalysisFailedError) -> httpx.Request:
    client, seen = _capture()
    async with client:
        await HttpAnalysisNotifier(client).notify_failed(TRUSTED, ANALYSIS_ID, failure)
    return seen[0]


async def test_섹션_셋이_계약_모양으로_실려_나간다() -> None:
    """**우리 코드는 snake_case이고 계약은 camelCase입니다.** 변환을 손으로 하지 않습니다.

    섹션 순서도 계약이 정한 것입니다 — `OVERVIEW → ACTION_ITEM → DECISION`.
    """
    assert json.loads((await _succeeded()).content) == {
        "analysisId": ANALYSIS_ID,
        "status": "SUCCEEDED",
        "sections": [
            {
                "kind": "OVERVIEW",
                "items": [{"content": "이번 회의는 배포 개선을 다뤘다.", "evidence": []}],
            },
            {
                "kind": "ACTION_ITEM",
                "items": [{"content": "민수: 배포 스크립트 수정", "evidence": ["01JSEG0000000"]}],
            },
            {
                "kind": "DECISION",
                "items": [
                    {"content": "배포 자동화를 다음 스프린트에 넣기로 정했다", "evidence": []}
                ],
            },
        ],
    }


async def test_뽑을_것이_없던_섹션도_kind로_나간다() -> None:
    """**kind가 통째로 빠진 것을 계약은 분석 실패로 읽습니다.** 빈 항목 목록으로 보냅니다."""
    body = json.loads((await _succeeded(result=result(overview=items("개요")))).content)

    assert [section["items"] for section in body["sections"]][1:] == [[], []]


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


async def test_server가_500을_주면_예외가_난다() -> None:
    """재시도하지 않습니다. server 워치독이 재요청하면 보관분이 다시 보냅니다."""
    client, _ = _capture(status=500)

    async with client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpAnalysisNotifier(client).notify_succeeded(TRUSTED, ANALYSIS_ID, RESULT)
