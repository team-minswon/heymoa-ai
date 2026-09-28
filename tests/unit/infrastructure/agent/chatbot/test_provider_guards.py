"""provider 마다 다른 규칙. 되돌릴 수 없는 쓰기를 프롬프트에 맡기지 않습니다."""

from langchain_core.messages import AIMessage, ToolMessage

from heymoa.infrastructure.agent.chatbot.providers.guards import (
    GITHUB_ALREADY_CREATED,
    GITHUB_CREATE,
    GITHUB_SEARCH,
    GITHUB_SEARCH_FIRST,
    LINEAR_ALREADY_CREATED,
    LINEAR_CREATE,
    guard_for,
)

linear = guard_for("linear")
github = guard_for("github")


def _created(tool: str) -> ToolMessage:
    return ToolMessage("만들었습니다", tool_call_id="c1", name=tool)


def _searched(tool: str) -> ToolMessage:
    return ToolMessage("찾았습니다", tool_call_id="c0", name=tool)


def test_linear는_한_작업에_이슈를_한_번만_만든다() -> None:
    blocked = linear({"name": LINEAR_CREATE}, [_created(LINEAR_CREATE)])
    assert blocked == LINEAR_ALREADY_CREATED


def test_linear는_첫_생성을_막지_않는다() -> None:
    assert linear({"name": LINEAR_CREATE}, [AIMessage("만들겠습니다")]) is None


def test_linear는_수정을_막지_않는다() -> None:
    assert linear({"name": "linear_update_issue"}, [_created(LINEAR_CREATE)]) is None


def test_실패한_생성은_다시_시도할_수_있다() -> None:
    failed = ToolMessage("실패", tool_call_id="c1", name=LINEAR_CREATE, status="error")
    assert linear({"name": LINEAR_CREATE}, [failed]) is None


def test_github는_검색_전에_생성을_막는다() -> None:
    blocked = github({"name": GITHUB_CREATE}, [AIMessage("만들겠습니다")])
    assert blocked == GITHUB_SEARCH_FIRST


def test_github는_검색을_거친_뒤에_통과시킨다() -> None:
    assert github({"name": GITHUB_CREATE}, [_searched(GITHUB_SEARCH)]) is None


def test_github도_두_번째_생성을_막는다() -> None:
    history = [_searched(GITHUB_SEARCH), _created(GITHUB_CREATE)]
    assert github({"name": GITHUB_CREATE}, history) == GITHUB_ALREADY_CREATED


def test_등록_안_된_provider는_아무것도_안_막는다() -> None:
    assert guard_for("notion")({"name": "notion_create_page"}, []) is None
