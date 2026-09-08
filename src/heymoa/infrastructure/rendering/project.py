import json
from typing import Any

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.infrastructure.rendering.meeting import render_meeting

__all__ = ["render_project"]


def render_project(inputs: ProjectInput) -> str:
    return json.dumps(
        {
            "project": _approved(inputs.project),
            "meeting": json.loads(render_meeting(inputs.meeting)) if inputs.meeting else None,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _approved(project: ProjectSnapshot) -> dict[str, Any]:
    items = {item.reference: index for index, item in enumerate(project.current_items, 1)}
    evidence = {item.id: index for index, item in enumerate(project.current_evidence, 1)}
    return {
        "description": project.description,
        "description_revision": project.description_revision,
        "approval_version": project.approval_version,
        "items": [
            {
                "number": index,
                "revision": item.reference.revision,
                "kind": item.kind,
                "content": item.content,
                "task_status": item.task_status,
                "assignee": item.assignee,
                "due": item.due,
                "evidence": [evidence[id_] for id_ in item.evidence],
            }
            for index, item in enumerate(project.current_items, 1)
        ],
        "relations": [
            {
                "source": items[item.source],
                "target": items[item.target],
                "kind": item.kind,
                "label": item.label,
                "definition_version": item.definition_version,
                "reason": item.reason,
                "conditions": item.conditions,
                "evidence": [evidence[id_] for id_ in item.evidence],
            }
            for item in project.current_relations
        ],
        "evidence": [
            {"number": index, "text": item.text}
            for index, item in enumerate(project.current_evidence, 1)
        ],
    }
