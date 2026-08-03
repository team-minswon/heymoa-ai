"""모델 하나를 만드는 법. 실제 호출은 하지 않습니다.

모델 이름이 provider를 담습니다. `bedrock/...`만 litellm으로 가고 나머지는 OpenAI
Responses API로 갑니다. 갈래마다 인자 이름이 다르고, **틀려도 생성은 성공합니다.**
그래서 값을 하나씩 짚습니다.
"""

from typing import Any

import pytest
from langchain_core.messages import HumanMessage
from langchain_litellm import ChatLiteLLM
from langchain_openai import ChatOpenAI

from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.llm.models import REQUEST_TIMEOUT_SECONDS, build

SPEC = NodeSpec(model="gpt-5.6-luna", effort=Effort.LOW, prompt="chat/note")
BEDROCK_SPEC = NodeSpec(
    model="bedrock/anthropic.claude-3", effort=Effort.LOW, prompt="chat/meeting"
)


def _openai(base: str | None = None) -> ChatOpenAI:
    model = build(SPEC, "sk-test", base)
    assert isinstance(model, ChatOpenAI)
    return model


def _bedrock(base: str | None = None) -> ChatLiteLLM:
    model = build(BEDROCK_SPEC, "sk-test", base)
    assert isinstance(model, ChatLiteLLM)
    return model


def _payload(model: ChatOpenAI) -> dict[str, Any]:
    """실제로 나갈 요청 본문입니다. 네트워크는 안 탑니다.

    **인스턴스에 값이 붙어 있는 것과 그 값이 요청에 실리는 것은 다릅니다.** 아래 셋은
    본문에 실려야만 의미가 있어서 속성 대신 여기를 봅니다.
    """
    return model._get_request_payload([HumanMessage("안녕하세요")], stop=None)  # noqa: SLF001


def test_openai는_responses_api로_나간다() -> None:
    """**`gpt-5.6`은 Chat Completions에서 도구와 같이 쓰면 추론 강도가 `none`일 때만
    안전합니다.** 도구를 붙이는 자리가 오케스트레이터와 provider 둘 다라 여기가 전제입니다.
    """
    assert _openai().use_responses_api is True


def test_응답_모양을_못박는다() -> None:
    """기본값이 환경변수를 읽습니다. 안 적으면 배포 환경마다 content 모양이 달라집니다."""
    assert _openai().output_version == "responses/v1"


def test_서버에_추론을_안_남긴다() -> None:
    """**`None`이면 서버가 저장한 것으로 취급합니다.**

    그러면 다음 왕복 입력에 `rs_...`·`msg_...` id가 실리는데, 우리 이력은 checkpoint에
    영구히 남습니다. 서버 item이 만료된 뒤 그 대화를 이어가면 매 턴 400이고 사용자에게
    복구할 방법이 없습니다.
    """
    assert _openai().store is False


def test_openai에_추론_강도를_필드로_내린다() -> None:
    """빠지면 provider 기본값(`medium`)으로 돌아서 도구 루프의 호출이 전부 길어집니다."""
    assert _openai().reasoning_effort == "low"


def test_openai도_토큰을_흘린다() -> None:
    """**안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.** 노드가 `ainvoke`로 부르는데,
    이 값이 없으면 토큰 콜백이 하나도 안 나서 그래프의 messages 스트림이 빕니다."""
    assert _openai().streaming is True


def test_openai에_한_호출_상한이_있다() -> None:
    assert _openai().request_timeout == REQUEST_TIMEOUT_SECONDS


def test_openai에는_stream_options를_안_싣는다() -> None:
    """Responses 경로는 이 인자를 안 씁니다. 사용량은 완료 청크로 옵니다.

    **`ChatOpenAI`는 모르는 인자를 버리지 않고 `model_kwargs`로 옮겨 payload에 실어
    보냅니다.** litellm처럼 조용히 사라지지 않고 요청이 400으로 돌아옵니다.
    """
    assert "stream_options" not in _openai().model_kwargs


def test_요청_본문에_store가_실린다() -> None:
    """**속성만 봐서는 이 값이 요청에 실리는지 모릅니다.** 안 실리면 서버가 저장한
    것으로 취급하고, 만료된 item id를 든 스레드가 매 턴 400을 냅니다.
    """
    assert _payload(_openai())["store"] is False


def test_요청_본문에_stream_options가_없다() -> None:
    """실려 나가면 Responses 엔드포인트가 400으로 돌려보냅니다."""
    assert "stream_options" not in _payload(_openai())


def test_요청_본문에_추론_강도가_실린다() -> None:
    """`reasoning_effort` 필드가 Responses 본문에서는 `reasoning.effort`가 됩니다.
    이름이 바뀌는 자리라 속성만 보면 빠진 것을 못 봅니다.
    """
    assert _payload(_openai())["reasoning"] == {"effort": "low"}


def test_openai의_빈_base_url은_기본_엔드포인트로_돌아간다() -> None:
    """`.env.example`을 그대로 복사하면 빈 문자열로 들어옵니다."""
    assert _openai(base="").openai_api_base is None


def test_bedrock은_litellm에_남는다() -> None:
    """이름이 곧 provider입니다. Responses API가 없는 쪽은 지금 경로 그대로 갑니다."""
    assert _bedrock().model == "bedrock/anthropic.claude-3"


def test_bedrock은_추론_강도를_model_kwargs로_내린다() -> None:
    assert _bedrock().model_kwargs["reasoning_effort"] == "low"


def test_bedrock도_토큰을_흘린다() -> None:
    assert _bedrock().streaming is True


def test_bedrock의_토큰_사용량을_켠다() -> None:
    """**안 켜면 스트리밍 응답에 사용량이 안 실립니다.** 캐시 적중률이 통째로 안 보입니다."""
    assert _bedrock().stream_options == {"include_usage": True}


def test_bedrock에_한_호출_상한이_있다() -> None:
    """없으면 provider가 매달릴 때 섹션 타임아웃이 걸릴 때까지 소켓을 붙듭니다."""
    assert _bedrock().request_timeout == REQUEST_TIMEOUT_SECONDS


def test_litellm은_모르는_인자를_조용히_버린다() -> None:
    """`extra="ignore"`라 이름을 틀리면 흔적 없이 사라집니다.

    실제로 `stream_usage=True`를 넘기고 있었고 사용량이 한 번도 안 실렸습니다.
    **이 성질 때문에 위 테스트들이 값을 하나씩 짚습니다.**
    """
    assert ChatLiteLLM.model_config["extra"] == "ignore"


def test_litellm은_빈_base_url을_안_떨군다() -> None:
    """**`ChatOpenAI`와 달리 빈 문자열이 그대로 남아 엔드포인트 자리로 갑니다.**

    그래서 떨구는 자리가 `ModelRegistry`이고, 그쪽 테스트가 그것을 지킵니다.
    """
    assert _bedrock(base="").api_base == ""


def test_키가_없으면_우리_이름으로_끊는다() -> None:
    """**그래프를 기동 때 엮으므로 이 실패는 부팅 실패입니다.**

    안 끊으면 우리가 안 쓰는 이름(`OPENAI_API_KEY`)을 대라는 남의 오류가 나가서,
    `.env`를 고쳐야 하는 사람이 어느 변수인지 못 찾습니다.
    """
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        build(SPEC, None, None)
