"""provider마다 다른 규칙. 되돌릴 수 없는 쓰기를 프롬프트에 맡기지 않습니다.

Linear는 멱등 키가 있어도 모델이 두 번 부르면 이슈가 둘 생깁니다. GitHub은 멱등
키 자체가 없어서 생성 전 검색이 유일한 방어입니다.
"""

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.providers import github, linear
from heymoa.infrastructure.agent.chatbot.providers.registry import guard_for


def _created(tool: str) -> ToolMessage:
    return ToolMessage("만들었습니다", tool_call_id="c1", name=tool)


def _searched(tool: str) -> ToolMessage:
    return ToolMessage("찾았습니다", tool_call_id="c0", name=tool)


def test_linear는_한_작업에_이슈를_한_번만_만든다() -> None:
    blocked = linear.guard_call({"name": linear.CREATE}, [_created(linear.CREATE)])
    assert blocked == linear.ALREADY_CREATED


def test_linear는_첫_생성을_막지_않는다() -> None:
    assert linear.guard_call({"name": linear.CREATE}, [AIMessage("만들겠습니다")]) is None


def test_linear는_수정을_막지_않는다() -> None:
    assert linear.guard_call({"name": "linear_update_issue"}, [_created(linear.CREATE)]) is None


def test_실패한_생성은_다시_시도할_수_있다() -> None:
    failed = ToolMessage("실패", tool_call_id="c1", name=linear.CREATE, status="error")
    assert linear.guard_call({"name": linear.CREATE}, [failed]) is None


def test_github는_검색_전에_생성을_막는다() -> None:
    blocked = github.guard_call({"name": github.CREATE}, [AIMessage("만들겠습니다")])
    assert blocked == github.SEARCH_FIRST


def test_github는_검색을_거친_뒤에_통과시킨다() -> None:
    assert github.guard_call({"name": github.CREATE}, [_searched(github.SEARCH)]) is None


def test_github도_두_번째_생성을_막는다() -> None:
    history = [_searched(github.SEARCH), _created(github.CREATE)]
    assert github.guard_call({"name": github.CREATE}, history) == github.ALREADY_CREATED


def test_등록_안_된_provider는_아무것도_안_막는다() -> None:
    assert guard_for("notion")({"name": "notion_create_page"}, []) is None


def test_registry가_이름으로_규칙을_찾는다() -> None:
    assert guard_for(linear.NAME) is linear.guard_call
