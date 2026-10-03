"""할 일 목록을 오케스트레이터가 읽는 계획 절과, 화면의 진행 줄로 옮깁니다."""

from collections.abc import Sequence

from heymoa.application.dto.chat_plan import Todo
from heymoa.infrastructure.tools.plan import circled, todo_name

__all__ = ["SECTION", "plan_section", "todo_line"]

SECTION = "plan"
"""지시문의 `{{plan}}` 슬롯 이름입니다."""

_STATUS = {"pending": "대기", "done": "완료", "failed": "실패", "blocked": "막힘"}

_HEAD = (
    "# 계획\n"
    "할 일마다 상태와 탐색이 보고한 발견입니다. 원 도구 결과는 실리지 않습니다. 대기가 남지 않았으면 발견을 "
    "대조해 답하거나, 모자라면 plan_write 으로 할 일을 더하거나 고칩니다."
)


def plan_section(plan: Sequence[Todo]) -> str:
    """할 일마다 번호·목표·상태 한 줄과 붙은 발견 줄입니다. 계획이 없으면 빈 문자열입니다."""
    if not plan:
        return ""
    lines = [_HEAD]
    for at, todo in enumerate(plan):
        where = f" · {', '.join(todo['notes'])}" if todo["notes"] else ""
        after = f" · {', '.join(todo['depends_on'])} 뒤" if todo["depends_on"] else ""
        lines.append(
            f"{circled(at)} [{todo['id']} · {_STATUS[todo['status']]}] {todo['goal']} "
            f"({todo['worker']}{where}{after})"
        )
        lines += [f"  {line}" for line in todo["finding"].splitlines() if line.strip()]
    return "\n".join(lines)


def todo_line(at: int, todo: Todo) -> str:
    """할 일 하나가 끝났다는 진행 줄입니다. 할 일 목록 진행 줄과 같은 마크다운 번호입니다. 예: 1. 완료 — 계약서 검토 · 기한이 금요일로 바뀌었어요."""
    outcome = f" · {todo['outcome']}" if todo.get("outcome") else ""
    return f"{at + 1}. {_STATUS[todo['status']]} — {todo_name(todo)}{outcome}"
