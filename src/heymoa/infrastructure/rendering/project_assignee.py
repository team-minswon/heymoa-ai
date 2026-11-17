"""프로젝트 할 일의 담당·기한을 모델에게 보이는 모양으로 옮깁니다. id 는 싣지 않고 이름·라벨만 싣습니다."""

from datetime import date

from heymoa.application.dto.assignee import PersonAssigneeDto, ProjectAssignee

__all__ = ["render_due", "render_project_assignee"]


def render_project_assignee(assignee: ProjectAssignee | None) -> dict[str, str] | None:
    if assignee is None:
        return None
    if isinstance(assignee, PersonAssigneeDto):
        return {"type": assignee.kind.value, "name": assignee.name}
    return {"type": "SPEAKER_LABEL", "label": assignee.label}


def render_due(due: date | None) -> str | None:
    return None if due is None else due.isoformat()
