"""상태 키 상수와 스키마가 갈라지지 않습니다.

키를 상수로 묶은 이유는 43곳에 흩어진 문자열 중 하나를 잘못 써도 런타임까지 가기
때문입니다. 그런데 상수와 TypedDict가 두 선언이라, 스키마에 키를 더하고 상수를
안 만들면 다시 리터럴이 새어 들어옵니다. 그것을 여기서 막습니다.

`behaviors.md`가 "`ChatState` 키를 바꾸면 기존 대화가 깨진다"고 적었는데 검증이
없었습니다. 아래 첫 테스트가 그 검증입니다.
"""

import ast
import pathlib

from heymoa.infrastructure.agent.chatbot import state

AGENT = pathlib.Path(state.__file__).parent

DECLARES = {"state.py", "events.py"}
"""이름을 선언하는 자리입니다. `events.py`의 `"messages"`는 상태 키가 아니라 스트림
모드 이름이고, 두 이름은 무관합니다."""

DECLARED = {
    state.MESSAGES,
    state.MESSAGE_ID,
    state.TURN_CONTENT,
    state.READ_NOTES,
    state.REFERENCES,
    state.HANDOFF,
    state.PROVIDER_MESSAGES,
    state.APPROVALS,
    state.SUMMARY,
    state.STEPS,
    state.PLAN,
    state.REPLANS,
}


def test_스키마의_모든_키에_상수가_있다() -> None:
    """스키마에 키를 더하면 상수도 같이 만들게 합니다."""
    assert set(state.AgentState.__annotations__) == DECLARED


def test_하위_상태는_이력을_안_본다() -> None:
    """provider가 부모 이력을 보면 프리필이 3배가 됩니다 (agent-design.md)."""
    assert state.MESSAGES not in state.ProviderState.__annotations__


def test_하위_상태의_키는_전부_부모에도_있다() -> None:
    """서브그래프는 공유 키로만 값을 주고받습니다. 부모에 없는 키는 안 올라옵니다."""
    assert set(state.ProviderState.__annotations__) <= set(state.AgentState.__annotations__)


def _literals(path: pathlib.Path) -> set[str]:
    """그 파일이 쓴 상태 키 문자열입니다. 주석과 docstring은 제외됩니다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in DECLARED
    }


def test_노드가_상태_키를_문자열로_쓰지_않는다() -> None:
    """`state.py` 밖에서 리터럴을 쓰면 오타가 런타임까지 갑니다."""
    offenders = {
        str(path.relative_to(AGENT)): sorted(found)
        for path in sorted(AGENT.rglob("*.py"))
        if path.name not in DECLARES and (found := _literals(path))
    }
    assert not offenders, (
        f"상태 키를 문자열로 쓴 자리가 있습니다: {offenders}\n"
        "`heymoa.infrastructure.agent.chatbot.state`의 상수를 import해서 쓰세요."
    )
