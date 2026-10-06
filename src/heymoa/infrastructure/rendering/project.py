import json
from typing import Any

from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto
from heymoa.infrastructure.rendering.project_assignee import render_due, render_project_assignee

__all__ = ["render_project"]


def render_project(project: ProjectSnapshotDto) -> str:
    return json.dumps(
        {"project": _approved(project)},
        ensure_ascii=False,
        separators=(",", ":"),
    )


# 모델 입력 한 덩어리의 모양을 한 자리에서 읽히게 두려고 쪼개지 않습니다.
def _approved(project: ProjectSnapshotDto) -> dict[str, Any]:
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
                "assignee": render_project_assignee(item.assignee),
                "due": render_due(item.due),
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
                "conditions": item.conditions,
                **({"reason": item.reason} if item.reason is not None else {}),
                **(
                    {"evidence": [evidence.number_of(id_) for id_ in item.evidence]}
                    if item.evidence
                    else {}
                ),
            }
            for item in project.current_relations
        ],
        "evidence": [
            {"number": evidence.number_of(item.id), "text": item.text}
            for item in project.current_evidence
        ],
    }
