"""할 일 목록이 의존 순서대로 풀리고, 못 도는 할 일은 막힘으로 끝나는가."""

from heymoa.application.dto.chat_plan import Todo, TodoStatus
from heymoa.application.services.chat_plan import ready, revise_plan, settle


def _todo(id: str, *after: str, status: TodoStatus = "pending", finding: str = "") -> Todo:
    return Todo(
        id=id,
        goal=f"{id} 목표",
        worker="meetings",
        notes=[],
        depends_on=list(after),
        status=status,
        finding=finding,
    )


def test_의존이_풀린_대기_할_일만_상한까지_고른다() -> None:
    plan = [_todo("t1"), _todo("t2"), _todo("t3", "t1"), _todo("t4")]

    assert [each["id"] for each in ready(plan, 2)] == ["t1", "t2"]


def test_앞_할_일이_끝나면_뒤_할_일이_풀린다() -> None:
    plan = settle(
        [_todo("t1"), _todo("t2", "t1")],
        [{"id": "t1", "status": "done", "finding": "찾음"}],
        {"meetings"},
    )

    assert [each["id"] for each in ready(plan, 4)] == ["t2"]


def test_앞_할_일이_실패하면_뒤_할_일은_막힘이다() -> None:
    plan = settle(
        [_todo("t1"), _todo("t2", "t1")],
        [{"id": "t1", "status": "failed", "finding": ""}],
        {"meetings"},
    )

    assert [each["status"] for each in plan] == ["failed", "blocked"]


def test_서로_기다리거나_없는_할_일을_기다리면_막힘이다() -> None:
    plan = settle([_todo("t1", "t2"), _todo("t2", "t1"), _todo("t3", "t9")], [], {"meetings"})

    assert [each["status"] for each in plan] == ["blocked", "blocked", "blocked"]


def test_다시_계획해도_끝난_할_일의_발견은_지킨다() -> None:
    current = [_todo("t1", status="done", finding="찾음")]

    revised = revise_plan(current, [_todo("t1", status="done"), _todo("t2")])

    assert [each["finding"] for each in revised] == ["찾음", ""]


def test_같은_번호를_두_번_적으면_앞의_것만_둔다() -> None:
    assert [
        each["goal"] for each in revise_plan([], [_todo("t1"), {**_todo("t1"), "goal": "뒤"}])
    ] == ["t1 목표"]


def test_이_범위에_없는_탐색을_맡긴_할_일은_실패다() -> None:
    plan = settle([{**_todo("t1"), "worker": "knowledge"}], [], {"meetings"})

    assert plan[0]["status"] == "failed"


def test_다시_돌다_실패한_할_일에는_앞서_붙은_결론이_남지_않는다() -> None:
    """실패 결과는 결론 칸 없이 옵니다. 앞 결론이 남으면 「실패 — … · 찾았어요」처럼 화면에 섭니다(APP-848)."""
    rerun = Todo(**_todo("t1"), outcome="제출일은 11월 17일이에요")

    plan = settle([rerun], [{"id": "t1", "status": "failed", "finding": ""}], {"meetings"})

    assert plan[0]["outcome"] == ""
