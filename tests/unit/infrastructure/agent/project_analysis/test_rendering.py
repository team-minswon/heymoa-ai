import json
from dataclasses import replace

from tests.unit.application.project_analysis import test_values as values

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.services.project_references import (
    resolve_approved,
    resolve_project_evidence,
)
from heymoa.infrastructure.rendering.project import render_project

snapshot = values.snapshot


def test_이력을_제외한_모델_번호가_현재_승인본으로_복원됩니다(snapshot: ProjectSnapshot) -> None:
    project = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    rendered = json.loads(render_project(ProjectInput(project)))["project"]
    first = rendered["items"][0]
    assert (
        resolve_approved(project, first["number"], first["revision"]),
        rendered["relations"],
        resolve_project_evidence(project, tuple(first["evidence"])),
    ) == (snapshot.items[1].reference, [], snapshot.items[1].evidence)


def test_저장된_미지의_관계_정의와_담당_기한_원문을_모델에_전달합니다(
    snapshot: ProjectSnapshot,
) -> None:
    snapshot = replace(
        snapshot, relations=(replace(snapshot.relations[0], conditions="이전 결정이 유효한 동안"),)
    )
    rendered = json.loads(render_project(ProjectInput(snapshot)))["project"]
    relation = rendered["relations"][0]
    action = rendered["items"][1]
    assert (
        relation["kind"],
        relation["label"],
        relation["definition_version"],
        relation["conditions"],
        action["assignee"],
        action["due"],
    ) == ("FUTURE_KIND", "새 의미", 2, "이전 결정이 유효한 동안", "담당 표현", "다음 주")
