"""도구 경계 자체. 도구가 늘어도 예외가 안 새는가.

한 도구가 새 예외를 내는 날 턴이 통째로 죽지 않게, 등록된 것 전부를 같은 방식으로 훑습니다.
"""

from typing import Any

from heymoa.infrastructure.tools import linear
from heymoa.infrastructure.tools.linear.issues import build_create_issue, build_update_issue
from tests.factories.chat import token_for
from tests.unit.infrastructure.tools.harness import replies as _replies
from tests.unit.infrastructure.tools.harness import run as _run
from tests.unit.infrastructure.tools.linear.bodies import UPDATE_BODY

TOKEN = token_for("linear")

# ── 경계 자체: 도구가 늘어도 예외가 안 샌다 ──────────────────────────


MALFORMED_DATA: dict[str, Any] = {
    key: ["upstream error"]
    for key in (
        "teams",
        "team",
        "issueLabels",
        "issueSearch",
        "issue",
        "issueCreate",
        "issueUpdate",
    )
}
"""GraphQL `data`의 모든 자리에 객체 대신 리스트가 온 200 응답입니다."""

MINIMAL_ARGS: dict[str, dict[str, Any]] = {
    "linear.list_teams": {},
    "linear.list_team_options": {"team_id": "T1"},
    "linear.search_issues": {"term": "루프백"},
    "linear.create_issue": {"team_id": "T1", "title": "제목"},
    "linear.update_issue": {"issue_id": "6deed810", "assignee_id": "U1"},
}


def test_모든_linear_도구가_이_파일에서_검사된다() -> None:
    """도구가 늘면 아래 성질 테스트도 같이 늘어야 합니다. 안 그러면 새 도구만 무방비입니다."""
    assert {spec.name for spec in linear.SPECS} == set(MINIMAL_ARGS)


async def test_모양이_틀린_200이_어떤_도구에서도_예외로_안_샌다() -> None:
    """**이 파일이 세 회차 연속 어긴 계약입니다.** 도구는 예외를 올리지 않습니다 —
    `ToolNode`가 그대로 다시 던져서 채팅 턴이 통째로 죽기 때문입니다.

    자리를 하나씩 막는 대신 도구를 만드는 길(`_linear_tool`)을 경계로 바꿨습니다.
    그래서 성질을 도구별이 아니라 `SPECS` 전체로 겁니다 — 새 도구가 이 성질을
    안 갖는 유일한 방법은 `@tool`을 직접 쓰는 것뿐이고, 그건 이 테스트가 잡습니다.
    """
    for spec in linear.SPECS:
        # 예외가 새면 여기서 테스트가 error로 끝납니다 — 그게 곧 턴이 죽는 상황입니다.
        result = await _run(
            spec.build, _replies({"data": MALFORMED_DATA}, []), **MINIMAL_ARGS[spec.name]
        )

        assert result.failed, f"{spec.name}이 모양 틀린 응답을 성공으로 돌려줬습니다"


async def test_수정_성공이_이슈_링크를_싣는다() -> None:
    """`ToolResult.url`은 "만들거나 고친 리소스" 자리입니다. 비워두면 SSE
    `tool_call_result`에 링크가 안 실려서 사용자가 결과를 바로 못 엽니다."""
    result = await _run(
        build_update_issue, _replies(UPDATE_BODY, []), issue_id="6deed810", assignee_id="U1"
    )

    assert result.url == "https://linear.app/y"


async def test_생성_url이_문자열이_아니면_링크_없이_성공한다() -> None:
    """Linear가 200과 함께 모양이 깨진 `url`(`{}`)을 줘도 그 시점에 이슈는 이미
    만들어진 뒤입니다. 여기서 도구를 실패로 뒤집으면 사용자가 이미 끝난 요청을
    중복으로 다시 보냅니다 — 링크만 빼고 성공으로 보고해야 합니다."""
    body = {"data": {"issueCreate": {"issue": {"identifier": "APP-1", "url": {}}}}}

    result = await _run(build_create_issue, _replies(body, []), team_id="T1", title="제목")

    assert not result.failed
    assert result.url is None


async def test_수정_url이_문자열이_아니면_링크_없이_성공한다() -> None:
    """생성과 같은 결함이 수정 경로에도 있었습니다 — 같은 모양으로 만드는 함수를
    같이 씁니다."""
    body = {"data": {"issueUpdate": {"issue": {"identifier": "APP-1", "url": 123}}}}

    result = await _run(
        build_update_issue, _replies(body, []), issue_id="6deed810", assignee_id="U1"
    )

    assert not result.failed
    assert result.url is None


async def test_생성_url_키가_없어도_링크_없이_성공한다() -> None:
    """**없는 것과 깨진 것을 똑같이 다뤄야 합니다.** `url` 값이 이상할 때는 성공으로
    두면서 키가 아예 없을 때만 `KeyError` → `_linear_tool` → 실패로 뒤집히면, 이미
    만들어진 이슈를 모델이 다시 만들어 두 개가 됩니다.
    """
    body = {"data": {"issueCreate": {"issue": {"identifier": "APP-1"}}}}

    result = await _run(build_create_issue, _replies(body, []), team_id="T1", title="제목")

    assert not result.failed, f"이미 만들어진 이슈인데 실패로 알렸습니다: {result.text}"
    assert "APP-1" in result.text


async def test_수정_url_키가_없어도_링크_없이_성공한다() -> None:
    body = {"data": {"issueUpdate": {"issue": {"identifier": "APP-1"}}}}

    result = await _run(
        build_update_issue, _replies(body, []), issue_id="6deed810", assignee_id="U1"
    )

    assert not result.failed, f"이미 반영된 수정인데 실패로 알렸습니다: {result.text}"
    assert "APP-1" in result.text


async def test_생성_identifier가_없어도_성공으로_알린다() -> None:
    """이슈 이름을 못 대지만 **쓰기가 끝났다는 사실은 알려야** 모델이 다시 안 만듭니다.
    실패로 돌리면 사용자에게 이슈가 둘 생깁니다."""
    body = {"data": {"issueCreate": {"issue": {"url": "https://linear.app/x"}}}}

    result = await _run(build_create_issue, _replies(body, []), team_id="T1", title="제목")

    assert not result.failed, f"이미 만들어진 이슈인데 실패로 알렸습니다: {result.text}"
    assert result.text == "이슈를 만들었습니다: https://linear.app/x"


async def test_수정_identifier가_없어도_성공으로_알린다() -> None:
    body = {"data": {"issueUpdate": {"issue": {"url": "https://linear.app/y"}}}}

    result = await _run(
        build_update_issue, _replies(body, []), issue_id="6deed810", assignee_id="U1"
    )

    assert not result.failed, f"이미 반영된 수정인데 실패로 알렸습니다: {result.text}"
    assert result.text == "이슈를 수정했습니다: https://linear.app/y"
