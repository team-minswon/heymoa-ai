"""할 일 목록을 오케스트레이터가 읽는 계획 절과, 화면의 진행 줄로 옮깁니다."""

from collections.abc import Mapping, Sequence

from heymoa.application.dto.chat_plan import Todo
from heymoa.infrastructure.tools.plan import circled, todo_name

__all__ = ["SECTION", "plan_section", "todo_line"]

SECTION = "plan"
"""지시문의 `{{plan}}` 슬롯 이름입니다."""

_STATUS = {"pending": "대기", "done": "완료", "failed": "실패", "blocked": "막힘"}
"""화면 진행 줄의 상태 이름입니다. 오케스트레이터가 읽는 계획 절은 문구 파일의 `chat/plan/status/*` 를 씁니다."""


def plan_section(plan: Sequence[Todo], phrases: Mapping[str, str]) -> str:
    """할 일마다 번호·목표·상태 한 줄과 붙은 발견 줄입니다. 계획이 없으면 빈 문자열입니다."""
    if not plan:
        return ""
    lines = [phrases["chat/plan/head"]]
    for at, todo in enumerate(plan):
        where = f" · {', '.join(todo['notes'])}" if todo["notes"] else ""
        depends = ", ".join(todo["depends_on"])
        after = f" · {phrases['chat/plan/after'].format(todos=depends)}" if depends else ""
        status = phrases[f"chat/plan/status/{todo['status']}"]
        lines.append(
            f"{circled(at)} [{todo['id']} · {status}] {todo['goal']} "
            f"({todo['worker']}{where}{after})"
        )
        lines += [f"  {line}" for line in todo["finding"].splitlines() if line.strip()]
    return "\n".join(lines)


def todo_line(at: int, todo: Todo, *, phrases: Mapping[str, str] | None = None) -> str:
    """할 일 하나가 끝났다는 진행 줄입니다. 할 일 목록 진행 줄과 같은 마크다운 번호입니다. 예: 1. 완료 — 계약서 검토 · 기한이 금요일로 바뀌었어요."""
    status = (phrases or {}).get(f"code/chat/plan/status/{todo['status']}", _STATUS[todo["status"]])
    outcome = f" · {todo['outcome']}" if todo.get("outcome") else ""
    return f"{at + 1}. {status} — {todo_name(todo, phrases=phrases)}{outcome}"
