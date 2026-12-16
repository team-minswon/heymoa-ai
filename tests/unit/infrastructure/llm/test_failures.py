"""게이트웨이 실패가 값 하나로 번역되는가.

**스트림 중 오류에는 상태 코드가 없습니다.** 우리 호출은 전부 스트림이라 그 경로가
핵심이고, 번역의 1차 근거를 본문에 두는 이유가 이것입니다.
"""

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage

from heymoa.infrastructure.llm.gateway.failures import (
    FailureKind,
    GatewayStreamStoppedError,
    check_blocked_output,
    translate,
)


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


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (ValueError("No generations found in stream."), FailureKind.OUTPUT_INVALID),
        (ValueError("prefix No generations found in stream."), FailureKind.UNKNOWN),
        (ValueError("잘못된 호출"), FailureKind.UNKNOWN),
    ],
)
def test_본문_없는_스트림의_SDK_오류만_구조화_출력_실패로_번역합니다(
    error: ValueError, kind: FailureKind
) -> None:
    assert translate(error).kind is kind


@pytest.mark.parametrize("kind", ["invalid_request", "context_length_exceeded", "unmapped"])
def test_명시한_오류_종류가_축약된_invalid_prompt보다_우선합니다(kind: str) -> None:
    body: dict[str, object] = {"code": "invalid_prompt", "metadata": {"error_type": kind}}
    assert translate(_api_error(body)).kind is FailureKind.UNKNOWN


def test_invalid_prompt는_즉시_재시도하지_않습니다() -> None:
    failure = translate(_api_error({"code": "invalid_prompt"}))
    assert (failure.kind, failure.retryable) == (FailureKind.INVALID_PROMPT, False)


@pytest.mark.parametrize(
    "body",
    [
        {"code": "content_filter"},
        {"code": 400, "metadata": {"error_type": "content_filter"}},
        {
            "code": 400,
            "metadata": {"raw": '{"error":{"code":"content_filter","message":"private-input"}}'},
        },
    ],
)
def test_명시적인_차단_코드는_400이어도_재시도하지_않습니다(body: dict[str, object]) -> None:
    failure = translate(_status_error(400, body))
    assert (failure.kind, failure.retryable, "private-input" in repr(failure)) == (
        FailureKind.MODERATION_BLOCKED,
        False,
        False,
    )


@pytest.mark.parametrize(
    "raw",
    ["content_filter private-input", '{"input":"content_filter"}', "{broken-json", "[]"],
)
def test_원문에_차단_단어만_있으면_차단으로_단정하지_않습니다(raw: str) -> None:
    failure = translate(_status_error(400, {"code": 400, "metadata": {"raw": raw}}))
    assert failure.kind is FailureKind.UNKNOWN


@pytest.mark.parametrize("status", [408, 409, 429, 500])
def test_일시적_상태_코드는_재시도_갈래다(status: int) -> None:
    assert translate(_status_error(status, {"code": status})).retryable is True


def test_이력이_마지막보다_가벼워도_가장_무거운_갈래를_낸다() -> None:
    """앞뒤 순서로 갈리면 같은 실패가 호출마다 다른 갈래가 됩니다."""
    body = {"code": 402, "metadata": {"previous_errors": [{"code": 503}]}}

    assert translate(_api_error(body)).kind is FailureKind.CREDIT_EXHAUSTED


def test_읽을_수_없는_이력_항목은_그것만_버린다() -> None:
    """이력 한 줄의 모양이 달라도 나머지 판정은 끝나야 합니다."""
    body = {"code": 503, "metadata": {"previous_errors": ["provider timeout", {"code": 402}]}}

    assert translate(_api_error(body)).kind is FailureKind.CREDIT_EXHAUSTED


def test_본문_코드가_상태_코드와_다르면_본문을_따른다() -> None:
    """게이트웨이는 자기 상태 코드로 감싸고 provider 가 낸 코드를 본문에 싣습니다."""
    assert translate(_status_error(429, {"code": 402})).kind is FailureKind.CREDIT_EXHAUSTED


def test_되비춘_입력이_없는_403은_권한_부족이다() -> None:
    """차단만 걸린 입력을 되비춥니다. 그 자리가 없으면 키 권한 문제입니다."""
    assert translate(_api_error({"code": 403})).kind is FailureKind.PERMISSION_DENIED


def test_본문이_없는_스트림_오류는_재시도하지_않는다() -> None:
    """상태 코드도 본문도 없으면 판정할 근거가 없습니다. 기본값이 옛 동작 쪽입니다."""
    request = httpx.Request("POST", "https://gw.example/api/v1/responses")
    failure = translate(openai.APIError("gateway", request, body=None))

    assert (failure.kind, failure.retryable) == (FailureKind.UNKNOWN, False)


LEAKED = "다음 분기 감원 계획을 논의했습니다"
"""provider 가 되비추는 회의 원문 자리입니다. 번역을 지나면 어디에도 안 남아야 합니다."""


@pytest.mark.parametrize(
    "body",
    [
        {"code": 402, "metadata": {"raw": LEAKED}},
        {"code": 403, "metadata": {"reasons": ["harassment"], "flagged_input": LEAKED}},
        {"code": 503, "metadata": {"raw": LEAKED, "provider_name": "Azure"}},
        {"code": 500, "metadata": {"previous_errors": [{"metadata": {"raw": LEAKED}}]}},
    ],
    ids=["잔액", "차단", "품귀", "이력"],
)
def test_어느_갈래에서도_되비친_입력이_남지_않는다(body: dict[str, object]) -> None:
    assert LEAKED not in repr(translate(_api_error(body)))


def test_provider_이름은_남긴다() -> None:
    """어느 provider 가 냈는지는 지표 라벨이 됩니다. 원문과 달리 입력을 안 담습니다."""
    body = {"code": 503, "metadata": {"provider_name": "Azure", "raw": LEAKED}}

    assert translate(_api_error(body)).provider == "Azure"


@pytest.mark.parametrize(
    "message",
    [
        AIMessage(content=[{"type": "refusal", "refusal": "private-response"}]),
        AIMessage(content=[{"type": "non_standard", "value": {"refusal": "private-response"}}]),
        AIMessage(content="", additional_kwargs={"refusal": "private-response"}),
    ],
)
def test_정상_완료된_refusal도_차단으로_분류합니다(message: AIMessage) -> None:
    with pytest.raises(GatewayStreamStoppedError) as found:
        check_blocked_output(message)
    assert (translate(found.value).kind, "private-response" in str(found.value)) == (
        FailureKind.MODERATION_BLOCKED,
        False,
    )
