"""하위 상태(provider 서브그래프)가 부모 상태와 키를 어떻게 나누는지입니다."""

from heymoa.infrastructure.agent.chatbot import graph_state


def test_하위_상태는_이력을_안_본다() -> None:
    """provider가 부모 이력을 보면 프리필이 3배가 됩니다 (agent-design.md)."""
    assert graph_state.MESSAGES not in graph_state.ProviderState.__annotations__


def test_하위_상태의_키는_전부_부모에도_있다() -> None:
    """서브그래프는 공유 키로만 값을 주고받습니다. 부모에 없는 키는 안 올라옵니다."""
    assert set(graph_state.ProviderState.__annotations__) <= set(
        graph_state.AgentState.__annotations__
    )
