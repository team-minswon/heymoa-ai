"""게이트웨이 클라이언트를 어떻게 만드는가. 실제 호출은 하지 않습니다.

**인자 이름이 요청 본문에서 바뀝니다.** 그래서 속성이 아니라 나갈 본문을 봅니다.
"""

from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.llm.models import build

SPEC = NodeSpec(model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt="chat/note")
BASE_URL = "https://gw.example/api/v1"
TIMEOUT_SECONDS = 120


def _model(**overrides: Any) -> ChatOpenAI:
    model = build(SPEC, "sk-test", BASE_URL, timeout_seconds=TIMEOUT_SECONDS, **overrides)
    assert isinstance(model, ChatOpenAI)
    return model


def _payload(model: ChatOpenAI) -> dict[str, Any]:
    """실제로 나갈 요청 본문입니다. 네트워크는 안 탑니다.

    **인스턴스에 값이 붙어 있는 것과 그 값이 요청에 실리는 것은 다릅니다.**
    """
    return model._get_request_payload([HumanMessage("안녕하세요")], stop=None)  # noqa: SLF001


def test_responses_api로_나간다() -> None:
    """**`gpt-5.6`은 Chat Completions에서 도구와 같이 쓰면 추론 강도가 `none`일 때만
    안전합니다.** 도구를 붙이는 자리가 오케스트레이터와 provider 둘 다라 여기가 전제입니다.
    """
    assert _model().use_responses_api is True


def test_응답_모양을_못박는다() -> None:
    """기본값이 환경변수를 읽습니다. 안 적으면 배포 환경마다 content 모양이 달라집니다."""
    assert _model().output_version == "responses/v1"


def test_토큰을_흘린다() -> None:
    """**안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.**"""
    assert _model().streaming is True


def test_모든_자리가_게이트웨이_주소로_나간다() -> None:
    assert _model().openai_api_base == BASE_URL


def test_한_호출_상한이_정책에서_온다() -> None:
    assert _model().request_timeout == TIMEOUT_SECONDS


def test_요청_본문에_store가_실린다() -> None:
    """**속성만 봐서는 이 값이 요청에 실리는지 모릅니다.** 안 실리면 서버가 저장한
    것으로 취급하고, 만료된 item id를 든 스레드가 매 턴 400을 냅니다.
    """
    assert _payload(_model())["store"] is False


def test_요청_본문에_stream_options가_없다() -> None:
    """게이트웨이가 사용량을 항상 싣습니다. 실려 나가면 400으로 돌아옵니다."""
    assert "stream_options" not in _payload(_model())


def test_요청_본문에_service_tier가_없다() -> None:
    """vendor 전용 인자입니다. 게이트웨이 표준이 받는 것만 싣습니다."""
    assert "service_tier" not in _payload(_model())


def test_요청_본문에_추론_강도가_실린다() -> None:
    """`reasoning_effort` 필드가 Responses 본문에서는 `reasoning.effort`가 됩니다."""
    assert _payload(_model())["reasoning"] == {"effort": "low"}


def test_출력_토큰_상한이_payload에_실린다() -> None:
    """게이트웨이 모델 396개 중 385개가 `max_tokens`를 신고합니다."""
    assert _payload(_model(output_token_limit=1024))["max_output_tokens"] == 1024


def test_키가_없으면_우리_이름으로_끊는다() -> None:
    """**그래프를 기동 때 엮으므로 이 실패는 부팅 실패입니다.**

    안 끊으면 우리가 안 쓰는 이름(`OPENAI_API_KEY`)을 대라는 남의 오류가 나가서,
    `.env`를 고쳐야 하는 사람이 어느 변수인지 못 찾습니다.
    """
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        build(SPEC, "", BASE_URL, timeout_seconds=TIMEOUT_SECONDS)


@pytest.mark.asyncio
async def test_max_retries_0은_provider_500을_한번만_요청합니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def fail(
        client: httpx.AsyncClient,
        request: httpx.Request,
        *args: Any,
        **kwargs: Any,
    ) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            500,
            request=request,
            json={"error": {"message": "provider failure", "type": "server_error"}},
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", fail)
    model = _model(max_retries=0)

    with pytest.raises(openai.InternalServerError):
        await model.ainvoke([HumanMessage("안녕하세요")])

    assert calls == 1
