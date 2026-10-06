import json
from dataclasses import replace

from tests.unit.application.project_analysis import test_values as values

from heymoa.application.dto.assignee import SpeakerLabelAssigneeDto
from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.project_analysis.references import (
    resolve_approved,
    resolve_project_evidence,
)
from heymoa.infrastructure.rendering.project import render_project

snapshot = values.snapshot


def test_이력을_제외한_모델_번호가_현재_승인본으로_복원됩니다(snapshot: ProjectSnapshotDto) -> None:
    project = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    rendered = json.loads(render_project(project))["project"]
    first = rendered["items"][0]
    assert (
        resolve_approved(project, first["number"], first["revision"]),
        rendered["relations"],
        resolve_project_evidence(project, tuple(first["evidence"])),
    ) == (snapshot.items[1].reference, [], snapshot.items[1].evidence)


def test_저장된_미지의_관계_정의와_담당_기한을_모델에_전달합니다(
    snapshot: ProjectSnapshotDto,
) -> None:
    snapshot = replace(
        snapshot, relations=(replace(snapshot.relations[0], conditions="이전 결정이 유효한 동안"),)
    )
    rendered = json.loads(render_project(snapshot))["project"]
    relation = rendered["relations"][0]
    action = rendered["items"][1]
    assert (
        relation["kind"],
        relation["label"],
        relation["definition_version"],
        relation["conditions"],
        action["assignee"],
        action["due"],
    ) == (
        "FUTURE_KIND",
        "새 의미",
        2,
        "이전 결정이 유효한 동안",
        {"type": "USER", "name": "민수"},
        "2026-09-18",
    )


def test_회의_라벨_담당은_회의_ID_없이_라벨만_모델에_보입니다(snapshot: ProjectSnapshotDto) -> None:
    action = replace(snapshot.items[1], assignee=SpeakerLabelAssigneeDto(Tsid(9), "S1"))
    rendered = json.loads(render_project(replace(snapshot, items=(snapshot.items[0], action))))
    assert rendered["project"]["items"][1]["assignee"] == {"type": "SPEAKER_LABEL", "label": "S1"}


def test_이유와_근거가_빈_승인_관계는_그_칸을_싣지_않습니다(snapshot: ProjectSnapshotDto) -> None:
    unexplained = replace(snapshot.relations[0], reason=None, evidence=())
    rendered = json.loads(render_project(replace(snapshot, relations=(unexplained,))))
    assert {"reason", "evidence"} & rendered["project"]["relations"][0].keys() == set()
