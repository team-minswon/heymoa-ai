"""할 일 진행 줄이 사용자용 한 줄만 싣나."""

from heymoa.application.dto.chat_plan import Todo
from heymoa.infrastructure.rendering.plan import todo_line
from heymoa.infrastructure.tools.plan import UNTITLED


def test_사용자용_한_줄이_없는_이전_할_일은_목표_대신_할_일로_보인다() -> None:
    """칸이 생기기 전 대화의 할 일입니다. 탐색 agent 에게 준 목표는 회의 번호를 써서 화면에 싣지 않습니다."""
    todo = Todo(
        id="t1",
        goal="N1 에서 정한 장소",
        worker="meetings",
        notes=["N1"],
        depends_on=[],
        status="done",
        finding="",
    )

    assert todo_line(0, todo) == f"1. 완료 — {UNTITLED}"


def test_계획_카드와_완료_줄은_빈_이름의_할_일도_같은_번호로_세운다() -> None:
    """카드가 빈 할 일을 건너뛰고 번호를 다시 매기면 「2. 완료」가 카드의 1번을 가리킵니다."""
    from heymoa.infrastructure.tools.plan import todo_name

    todos = [{"headline": " "}, {"headline": "둘째"}]

    assert [todo_name(each) for each in todos] == [UNTITLED, "둘째"]


def test_이름에_줄바꿈이_있어도_완료_줄은_한_줄이다() -> None:
    todo = Todo(
        id="t1",
        goal="g",
        headline="출시\n회의",
        worker="meetings",
        notes=[],
        depends_on=[],
        status="done",
        finding="",
    )

    assert "\n" not in todo_line(0, todo)


def test_할_일_목록과_완료_줄은_마크다운이_같은_번호의_목록으로_읽는다() -> None:
    """화면이 마크다운으로 그려도 번호가 어긋나지 않아야 합니다. 완료 줄의 번호는 목록의 번호입니다."""
    from markdown_it import MarkdownIt

    from heymoa.infrastructure.tools.plan import plan_lines

    todos = [
        Todo(
            id=f"t{at}",
            goal="g",
            headline=name,
            worker="meetings",
            notes=[],
            depends_on=[],
            status="done",
            finding="",
        )
        for at, name in enumerate(["첫째", " ", "셋째"])
    ]
    parse = MarkdownIt("commonmark").parse
    listed = [t.content for t in parse(plan_lines(todos)) if t.type == "inline"]
    starts = [
        t.attrGet("start") or 1
        for t in parse(todo_line(2, todos[2]))
        if t.type == "ordered_list_open"
    ]

    assert (listed, starts) == (["첫째", UNTITLED, "셋째"], [3])
