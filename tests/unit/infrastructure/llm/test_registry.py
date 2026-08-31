"""같은 조합은 한 번만 만듭니다. 몇 개 만드는지만 봅니다."""

from heymoa.application.policies.nodes import Capability, Effort, NodeSpec
from heymoa.infrastructure.llm.registry import ModelRegistry


def _spec(model: str = "openai/gpt-5.6-luna", effort: Effort = Effort.LOW) -> NodeSpec:
    return NodeSpec(model=model, effort=effort, prompt="chat/meeting")


def _registry() -> ModelRegistry:
    return ModelRegistry(
        "sk-test",
        "https://gw.example/api/v1",
        timeout_seconds=120,
        providers=("openai", "azure"),
    )


def test_같은_조합은_같은_인스턴스다() -> None:
    """노드마다 새로 만들면 커넥션 풀이 노드 수만큼 생깁니다."""
    registry = _registry()

    assert registry.chat_model(_spec()) is registry.chat_model(_spec())


def test_모델이_다르면_따로_만든다() -> None:
    registry = _registry()

    assert registry.chat_model(_spec()) is not registry.chat_model(_spec(model="openai/gpt-5"))


def test_강도가_다르면_따로_만든다() -> None:
    """**같은 모델이라도 강도가 다르면 다른 클라이언트입니다.** 키를 모델만으로 잡으면
    먼저 만들어진 강도가 전부에 쓰입니다."""
    registry = _registry()

    assert registry.chat_model(_spec()) is not registry.chat_model(_spec(effort=Effort.HIGH))


def test_프롬프트가_달라도_같은_인스턴스다() -> None:
    """프롬프트는 호출 인자이지 클라이언트의 성질이 아닙니다."""
    registry = _registry()
    other = NodeSpec(model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt="chat/note")

    assert registry.chat_model(_spec()) is registry.chat_model(other)


def test_retry_소유자가_다르면_모델_인스턴스를_나누어_씁니다() -> None:
    registry = _registry()

    default = registry.chat_model(_spec())
    no_retry = registry.chat_model(_spec(), max_retries=0)

    assert default is not no_retry


def test_출력_상한이_다르면_모델_인스턴스를_나누어_씁니다() -> None:
    registry = _registry()

    default = registry.chat_model(_spec())
    capped = registry.chat_model(_spec(), output_token_limit=1024)

    assert capped is registry.chat_model(_spec(), output_token_limit=1024)
    assert default is not capped


def test_자리를_좁히면_다른_인스턴스를_받는다() -> None:
    """**안 나누면 좁힌 자리와 안 좁힌 자리가 같은 클라이언트를 나눠 씁니다.**
    그러면 좁힌 자리가 허용 밖 provider 로 나갑니다."""
    registry = _registry()
    narrowed = NodeSpec(
        model="openai/gpt-5.6-luna",
        effort=Effort.LOW,
        prompt="chat/meeting",
        providers=("openai",),
    )

    assert registry.chat_model(_spec()) is not registry.chat_model(narrowed)


def _narrowed(*providers: str) -> NodeSpec:
    return NodeSpec(
        model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt="chat/meeting", providers=providers
    )


def test_같은_목록으로_좁힌_두_자리는_같은_인스턴스다() -> None:
    """키가 값이 아니라 정체성으로 잡히면 자리 수만큼 커넥션 풀이 생깁니다."""
    registry = _registry()

    assert registry.chat_model(_narrowed("openai")) is registry.chat_model(_narrowed("openai"))


def test_전역과_같은_목록을_적은_자리는_전역_자리와_같은_인스턴스다() -> None:
    """적었느냐 안 적었느냐는 클라이언트의 성질이 아닙니다. 나가는 목록이 성질입니다."""
    registry = _registry()

    assert registry.chat_model(_spec()) is registry.chat_model(_narrowed("openai", "azure"))


def test_같은_목록을_다르게_적어도_같은_인스턴스다() -> None:
    """대소문자와 순서는 요청이 들고 가는 `only` 를 바꾸지 않습니다. 키가 그것을 안
    모으면 같은 목록을 적은 자리 수만큼 커넥션 풀이 생깁니다."""
    registry = _registry()

    assert registry.chat_model(_narrowed("OpenAI", "Azure")) is registry.chat_model(
        _narrowed("azure", "openai")
    )


class _StructuredSpec(NodeSpec):
    """구조화 출력을 요구하는 자리입니다. 분석 섹션과 live 분류가 이 모양입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class _ToolSpec(NodeSpec):
    """도구를 요구하는 자리입니다. 채팅의 오케스트레이터와 provider 가 이 모양입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


def test_요구_기능이_다르면_따로_만든다() -> None:
    """**요구가 요청 본문의 `require_parameters` 를 가릅니다.** 키가 그것을 안 담으면
    모델·강도·재시도·상한·목록이 같은 두 자리가 먼저 만들어진 쪽의 클라이언트를 물려받아,
    도구를 쓰는 자리가 매 턴 404 입니다."""
    registry = _registry()
    fields = {"model": "openai/gpt-5.6-luna", "effort": Effort.LOW, "prompt": "chat/meeting"}

    assert registry.chat_model(_StructuredSpec(**fields)) is not registry.chat_model(
        _ToolSpec(**fields)
    )
