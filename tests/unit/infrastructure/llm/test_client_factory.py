"""게이트웨이 클라이언트를 어떻게 만드는가. 실제 호출은 하지 않습니다.

**인자 이름이 요청 본문에서 바뀝니다.** 그래서 속성이 아니라 나갈 본문을 봅니다.
"""

import contextlib
import json
from typing import Any

import httpx
import openai
import pytest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from heymoa.application.policies.nodes import Capability, Effort, NodeSpec
from heymoa.infrastructure.llm.gateway.client_factory import ClientOptions, build

SPEC = NodeSpec(model="openai/gpt-6-luna", effort=Effort.LOW, prompt="chat/note")


class StructuredSpec(NodeSpec):
    """구조화 출력을 요구하는 자리입니다. 분석 섹션과 live 분류가 이 모양입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class ToolSpec(NodeSpec):
    """도구를 요구하는 자리입니다. 채팅의 오케스트레이터와 provider 가 이 모양입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


STRUCTURED_SPEC = StructuredSpec(model=SPEC.model, effort=SPEC.effort, prompt=SPEC.prompt)
TOOL_SPEC = ToolSpec(model=SPEC.model, effort=SPEC.effort, prompt=SPEC.prompt)
BASE_URL = "https://gw.example/api/v1"
PROVIDERS = ("openai", "azure")
TIMEOUT_SECONDS = 120


def _model(**overrides: Any) -> ChatOpenAI:
    model = build(
        ClientOptions.of(SPEC, PROVIDERS, **overrides),
        "sk-test",
        BASE_URL,
        timeout_seconds=TIMEOUT_SECONDS,
    )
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
        build(ClientOptions.of(SPEC, PROVIDERS), "", BASE_URL, timeout_seconds=TIMEOUT_SECONDS)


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


def _sent_body(**overrides: Any) -> dict[str, Any]:
    return _sent_body_with(PROVIDERS, **overrides)


def _sent_body_with(
    providers: tuple[str, ...], *, spec: NodeSpec = SPEC, **overrides: Any
) -> dict[str, Any]:
    """**실제로 나가는 HTTP 본문입니다.**

    `_get_request_payload` 로는 모자랍니다 — 거기 보이는 것이 SDK 인자로 그대로 들어가서,
    `provider` 를 그 자리에 넣으면 `create()` 가 `TypeError` 를 냅니다. 실려 나가는지는
    소켓으로 나가는 본문을 봐야 압니다.
    """
    sent: dict[str, Any] = {}

    def capture(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            request=request,
            json={"id": "resp_1", "object": "response", "status": "completed", "output": []},
        )

    model = build(
        ClientOptions.of(spec, providers, **overrides),
        "sk-test",
        BASE_URL,
        timeout_seconds=TIMEOUT_SECONDS,
        http_client=httpx.Client(transport=httpx.MockTransport(capture)),
    )
    # 응답은 안 봅니다. 이 테스트가 보는 것은 **나가는 본문**입니다.
    with contextlib.suppress(ValueError):
        model.invoke([HumanMessage("안녕하세요")])
    return sent


def test_허용_목록이_요청_본문에_실린다() -> None:
    """**목록을 기동에서만 보면 실행 중에는 아무 데나 갑니다.** 목록을 만든 이유가 회의
    전사가 지나도 되는 범위라, 그 범위는 매 요청이 들고 가야 합니다."""
    assert _sent_body()["provider"]["only"] == list(PROVIDERS)


@pytest.mark.parametrize("spec", [SPEC, STRUCTURED_SPEC, TOOL_SPEC])
def test_모든_자리가_학습_거부_조건을_싣고_무보관은_싣지_않는다(spec: NodeSpec) -> None:
    """채팅·요약·실시간 모두 이 조립을 지납니다. 무보관을 실으면 Azure 로만 가서 콘텐츠 필터에
    막힙니다(APP-1481)."""
    provider = _sent_body_with(PROVIDERS, spec=spec)["provider"]
    assert (provider.get("zdr"), provider["data_collection"]) == (None, "deny")


def test_정책에_적은_순서대로_provider_를_시도한다() -> None:
    """순서가 없으면 게이트웨이가 나눠 보내서 앞에 적은 provider 가 우선이 아닙니다(APP-1481)."""
    provider = _sent_body_with(PROVIDERS, spec=SPEC)["provider"]
    assert provider["order"] == list(PROVIDERS)


def test_도구가_없는_자리는_require_parameters_를_켠다() -> None:
    """**기동 검증은 그런 엔드포인트가 있다는 것까지만 봅니다.**

    실제 요청이 그리로 간다는 보장은 이 인자가 만듭니다. 구조화 출력을 요구하는 자리가
    그것을 못 하는 엔드포인트로 가면 그 회차가 통째로 죽습니다.
    """
    assert (
        _sent_body_with(PROVIDERS, spec=STRUCTURED_SPEC)["provider"]["require_parameters"] is True
    )


def test_도구를_쓰는_자리는_require_parameters_를_안_켠다() -> None:
    """**우리가 보내는 인자와 provider 가 신고하는 어휘가 같은 집합이 아닙니다.**

    `parallel_tool_calls`(langchain 이 도구를 붙이면 자동으로 싣습니다)를 신고하는 모델이
    396개 중 5개뿐이라, 켜면 채팅이 매번 404 입니다. 그쪽 기능 보장은 기동 검증이 맡습니다.
    """
    assert "require_parameters" not in _sent_body_with(PROVIDERS, spec=TOOL_SPEC)["provider"]


def test_허용_목록이_슬러그로_정규화되어_실린다() -> None:
    """**기동 검증과 요청이 같은 어휘를 봐야 합니다.** 게이트웨이는 신고 이름을
    두 조각(`Amazon Bedrock`)으로 주고 라우팅은 슬러그(`amazon-bedrock`)로 받습니다.
    """
    assert _sent_body_with(("Amazon Bedrock",))["provider"]["only"] == ["amazon-bedrock"]


class ToolAndSchemaSpec(NodeSpec):
    """도구도 쓰고 구조화 출력도 받는 자리입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS, Capability.STRUCTURED_OUTPUTS}


def test_도구를_함께_요구하면_구조화_출력이_있어도_안_켠다() -> None:
    """**도구 요구가 판정을 이깁니다.** 다른 요구가 하나라도 있으면 켜는 식으로 짜면
    채팅이 매 턴 404 입니다 — `parallel_tool_calls` 를 신고하는 모델이 거의 없습니다."""
    spec = ToolAndSchemaSpec(model=SPEC.model, effort=SPEC.effort, prompt=SPEC.prompt)

    assert "require_parameters" not in _sent_body_with(PROVIDERS, spec=spec)["provider"]


def test_require_parameters_를_켜도_허용_목록은_그대로_실린다() -> None:
    """켜는 것은 좁히기이지 갈아치우기가 아닙니다. `only` 가 사라지면 통제가 풀립니다."""
    assert _sent_body_with(PROVIDERS, spec=STRUCTURED_SPEC)["provider"]["only"] == list(PROVIDERS)


def test_허용_목록이_비면_우리_말로_끊는다() -> None:
    """빈 목록으로 나가면 매 호출이 404 입니다. 기동에서 끊는 편이 낫습니다."""
    with pytest.raises(ValueError, match="허용 provider"):
        build(ClientOptions.of(SPEC, ()), "sk-test", BASE_URL, timeout_seconds=TIMEOUT_SECONDS)


def test_모든_자리가_게이트웨이_주소로_나간다() -> None:
    assert _model().openai_api_base == BASE_URL


def test_한_호출_상한이_정책에서_온다() -> None:
    assert _model().request_timeout == TIMEOUT_SECONDS
