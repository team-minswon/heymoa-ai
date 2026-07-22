"""provider별로 ChatOpenAI를 어떻게 만드는가. 실제 호출은 하지 않습니다."""

import pytest
from pydantic import SecretStr

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.llm import VLLM_DUMMY_KEY, build_chat_model


def test_vllm은_키가_없어도_뜬다() -> None:
    """vLLM은 키를 보지 않지만 클라이언트는 비어 있으면 생성 자체를 거절합니다."""
    model = build_chat_model(
        Settings(
            llm_provider="vllm",
            llm_base_url="http://localhost:8001/v1",
            openai_api_key=SecretStr(""),
        )
    )

    assert model.openai_api_key == SecretStr(VLLM_DUMMY_KEY)


def test_빈_base_url은_기본_엔드포인트로_돌아간다() -> None:
    """`.env.example`을 그대로 복사하면 빈 문자열로 들어옵니다."""
    model = build_chat_model(Settings(llm_base_url="", openai_api_key=SecretStr("sk-test")))

    assert model.openai_api_base is None


def test_bedrock은_아직_없다() -> None:
    with pytest.raises(NotImplementedError):
        build_chat_model(Settings(llm_provider="bedrock"))
