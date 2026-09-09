import json
from typing import Any

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.infrastructure.rendering.meeting import meeting_content

__all__ = ["render_project", "render_projects"]


def render_project(inputs: ProjectInput) -> str:
    return json.dumps(
        {
            "project": _approved(inputs.project),
            "meeting": meeting_content(inputs.meeting) if inputs.meeting else None,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def render_projects(inputs: ProjectInput) -> str:
    """프로젝트 간 연결의 입력입니다. 프로젝트마다 번호를 달고 각자의 승인본을 통째로 싣습니다."""
    numbers = inputs.project_numbers()
    return json.dumps(
        {
            "projects": [
                {"number": numbers.number_of(snapshot.project_id), **_approved(snapshot)}
                for snapshot in inputs.snapshots
            ]
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _approved(project: ProjectSnapshot) -> dict[str, Any]:
    items = project.item_numbers()
    evidence = project.evidence_numbers()
    return {
        "description": project.description,
        "description_revision": project.description_revision,
        "approval_version": project.approval_version,
        "items": [
            {
                "number": items.number_of(item.reference),
                "revision": item.reference.revision,
                "kind": item.kind,
                "content": item.content,
                "task_status": item.task_status,
                "assignee": item.assignee,
                "due": item.due,
                "evidence": [evidence.number_of(id_) for id_ in item.evidence],
            }
            for item in project.current_items
        ],
        "relations": [
            {
                "source": items.number_of(item.source),
                "target": items.number_of(item.target),
                "kind": item.kind,
                "label": item.label,
                "definition_version": item.definition_version,
                "reason": item.reason,
                "conditions": item.conditions,
                "evidence": [evidence.number_of(id_) for id_ in item.evidence],
            }
            for item in project.current_relations
        ],
        "evidence": [
            {"number": evidence.number_of(item.id), "text": item.text}
            for item in project.current_evidence
        ],
    }
