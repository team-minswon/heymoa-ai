"""게이트웨이 실패가 값 하나로 번역되는가.

**스트림 중 오류에는 상태 코드가 없습니다.** 우리 호출은 전부 스트림이라 그 경로가
핵심이고, 번역의 1차 근거를 본문에 두는 이유가 이것입니다.
"""

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException

from heymoa.infrastructure.llm.failures import FailureKind, translate


def _api_error(body: dict[str, object]) -> openai.APIError:
    """스트림 청크의 `error` 키가 이 모양으로 올라옵니다 (`openai/_streaming.py`)."""
    request = httpx.Request("POST", "https://gw.example/api/v1/responses")
    return openai.APIError("gateway", request, body=body)


def _status_error(status: int, body: dict[str, object]) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://gw.example/api/v1/responses")
    response = httpx.Response(status, request=request, json={"error": body})
    return openai.APIStatusError("gateway", response=response, body=body)


def test_상태_코드_없는_스트림_오류도_잔액으로_식별한다() -> None:
    failure = translate(_api_error({"code": 402, "message": "credits"}))

    assert failure.kind is FailureKind.CREDIT_EXHAUSTED


def test_잔액_소진은_그_호출_안에서_다시_부르지_않는다() -> None:
    """거절은 과금되지 않습니다. 곧바로 다시 부르지만 않으면 돈이 안 새고, 충전하면
    다음 주기가 저절로 통과합니다."""
    assert translate(_api_error({"code": 402})).retryable is False


def test_허용_목록_불일치는_설정_실패다() -> None:
    body = {"code": 404, "metadata": {"requested_providers": ["groq"], "available_providers": []}}

    failure = translate(_api_error(body))

    assert (failure.kind, failure.retryable) == (FailureKind.PROVIDER_NOT_ALLOWED, False)


def test_일시적_품귀는_허용_목록_불일치와_다르다() -> None:
    failure = translate(_api_error({"code": 503}))

    assert (failure.kind, failure.retryable) == (FailureKind.PROVIDER_BUSY, True)


def test_모델_다운은_다시_불러볼_수_있다() -> None:
    assert translate(_api_error({"code": 502})).kind is FailureKind.MODEL_UNAVAILABLE


def test_차단은_다시_불러도_같은_답이다() -> None:
    body = {"code": 403, "metadata": {"reasons": ["harassment"], "flagged_input": "회의 원문"}}

    failure = translate(_api_error(body))

    assert (failure.kind, failure.retryable) == (FailureKind.MODERATION_BLOCKED, False)


def test_자격_증명_거부는_권한_부족이다() -> None:
    assert translate(_status_error(401, {"code": 401})).kind is FailureKind.PERMISSION_DENIED


def test_이전_시도_이력에서_가장_무거운_갈래를_고른다() -> None:
    """마지막만 보면 갈래를 잘못 잡습니다. 실패 하나가 실제로는 실패 여럿입니다."""
    body = {"code": 503, "metadata": {"previous_errors": [{"code": 402}]}}

    assert translate(_api_error(body)).kind is FailureKind.CREDIT_EXHAUSTED


def test_번역이_provider_원문을_옮기지_않는다() -> None:
    """**원문을 담는 자리를 번역이 전부 지웁니다.** 그래야 로그와 예외에 안 샙니다."""
    body = {
        "code": 400,
        "message": "Provider returned error",
        "metadata": {"raw": '{"input": "회의 원문"}', "provider_name": "Azure"},
    }

    assert "회의 원문" not in repr(translate(_api_error(body)))


def test_시간_초과는_시간_초과다() -> None:
    assert translate(TimeoutError()).kind is FailureKind.TIMEOUT


def test_연결_실패는_다시_불러볼_수_있다() -> None:
    error = httpx.ConnectError("연결이 끊겼습니다")

    assert (translate(error).kind, translate(error).retryable) == (FailureKind.CONNECTION, True)


def test_구조화_출력_위반은_재시도_갈래다() -> None:
    """모델이 실패한 것이지 server 가 실패한 것이 아닙니다."""
    assert translate(OutputParserException("스키마 위반")).retryable is True


def test_못_알아본_실패는_재시도하지_않는다() -> None:
    """기본값이 옛 동작 쪽입니다 — 모르는 실패가 지금보다 나빠지지는 않게 합니다."""
    failure = translate(RuntimeError("무엇인지 모릅니다"))

    assert (failure.kind, failure.retryable) == (FailureKind.UNKNOWN, False)


@pytest.mark.parametrize("status", [408, 409, 429, 500])
def test_일시적_상태_코드는_재시도_갈래다(status: int) -> None:
    assert translate(_status_error(status, {"code": status})).retryable is True
