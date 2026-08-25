"""같은 조합은 한 번만 만듭니다. 몇 개 만드는지만 봅니다."""

from langchain_litellm import ChatLiteLLM

from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.llm.registry import ModelRegistry


def _spec(model: str = "gpt-5", effort: Effort = Effort.LOW) -> NodeSpec:
    return NodeSpec(model=model, effort=effort, prompt="chat/meeting")


def test_같은_조합은_같은_인스턴스다() -> None:
    """노드마다 새로 만들면 커넥션 풀이 노드 수만큼 생깁니다."""
    registry = ModelRegistry("sk-test")

    assert registry.chat_model(_spec()) is registry.chat_model(_spec())


def test_모델이_다르면_따로_만든다() -> None:
    registry = ModelRegistry("sk-test")

    assert registry.chat_model(_spec()) is not registry.chat_model(_spec(model="gpt-5-mini"))


def test_강도가_다르면_따로_만든다() -> None:
    """**같은 모델이라도 강도가 다르면 다른 클라이언트입니다.** 키를 모델만으로 잡으면
    먼저 만들어진 강도가 전부에 쓰입니다."""
    registry = ModelRegistry("sk-test")

    assert registry.chat_model(_spec()) is not registry.chat_model(_spec(effort=Effort.HIGH))


def test_프롬프트가_달라도_같은_인스턴스다() -> None:
    """프롬프트는 호출 인자이지 클라이언트의 성질이 아닙니다."""
    registry = ModelRegistry("sk-test")
    other = NodeSpec(model="gpt-5", effort=Effort.LOW, prompt="chat/note")

    assert registry.chat_model(_spec()) is registry.chat_model(other)


def test_retry_소유자가_다르면_모델_인스턴스를_나누어_씁니다() -> None:
    registry = ModelRegistry("sk-test")

    default = registry.chat_model(_spec())
    no_retry = registry.chat_model(_spec(), max_retries=0)

    assert default is registry.chat_model(_spec())
    assert no_retry is registry.chat_model(_spec(), max_retries=0)
    assert default is not no_retry


def test_service_tier가_다르면_모델_인스턴스를_나누어_씁니다() -> None:
    registry = ModelRegistry("sk-test")

    default = registry.chat_model(_spec())
    priority = registry.chat_model(_spec(), service_tier="priority")

    assert priority is registry.chat_model(_spec(), service_tier="priority")
    assert default is not priority


def test_빈_키는_없는_것으로_본다() -> None:
    """빈 문자열을 그대로 넘기면 클라이언트가 그것을 자격증명으로 씁니다."""
    assert ModelRegistry("")._api_key is None  # noqa: SLF001 — 정규화 자체가 검증 대상입니다


def test_빈_주소는_없는_것으로_본다() -> None:
    """**여기서 안 떨구면 litellm이 빈 문자열을 엔드포인트로 씁니다.**

    `.env.example`을 그대로 복사하면 `LLM_BASE_URL`이 이 모양으로 들어옵니다.
    OpenAI 쪽은 클라이언트가 스스로 떨구지만 Bedrock 쪽은 안 떨굽니다.
    """
    model = ModelRegistry("sk-test", "").chat_model(_spec(model="bedrock/anthropic.claude-3"))
    assert isinstance(model, ChatLiteLLM) and model.api_base is None
