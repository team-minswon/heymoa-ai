"""프로젝트 두 자리의 케이스를 제품 입력으로 읽습니다.

회의 → 프로젝트 관계 케이스는 후보 검색 뒤의 판정 입력을 고정합니다. 후보 수집은 색인·그래프에 기대어
순수하게 재현할 수 없어, 카드가 적은 규칙대로 케이스의 `candidates` 에서 `ProjectRelationInputDto` 을
만듭니다. 프로젝트 개념 요약 케이스는 요청 wire 를 제품 스키마로 읽습니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.meeting.cases import to_meeting_input
from benchmarks.project.expectations import ProjectRelationExpectation, ProjectSummaryExpectation
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.dto.project_analysis.input import (
    ApprovedItemDto,
    ApprovedReferenceDto,
    ProjectInputDto,
    ProjectSnapshotDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.presentation.schemas.project_input import ProjectInputBody

__all__ = [
    "RelationCase",
    "SummaryCase",
    "load_relation_cases",
    "load_summary_cases",
    "read_relation_case",
    "read_summary_case",
]

_EXPECT = "expect"


@dataclass(frozen=True, slots=True)
class RelationCase:
    inputs: ProjectRelationInputDto
    expectation: ProjectRelationExpectation
    """`expect/` 의 같은 이름 파일입니다."""


@dataclass(frozen=True, slots=True)
class SummaryCase:
    inputs: ProjectInputDto
    expectation: ProjectSummaryExpectation


def load_relation_cases(folder: Path) -> dict[str, RelationCase]:
    """폴더의 케이스를 파일 이름 순으로 읽습니다. 키는 확장자를 뺀 파일 이름입니다."""
    return {path.stem: read_relation_case(path) for path in sorted(folder.glob("*.json"))}


def load_summary_cases(folder: Path) -> dict[str, SummaryCase]:
    return {path.stem: read_summary_case(path) for path in sorted(folder.glob("*.json"))}


def read_relation_case(path: Path) -> RelationCase:
    raw = _read_json(path)
    meeting = to_meeting_input(raw["meeting"])
    snapshot = ProjectInputBody.model_validate({"project": raw["project"]}).to_input().project
    expectation = ProjectRelationExpectation.model_validate_json(_read_expectation(path))
    return RelationCase(_to_relation_input(meeting, snapshot, raw["candidates"]), expectation)


def read_summary_case(path: Path) -> SummaryCase:
    raw = _read_json(path)
    inputs = ProjectInputBody.model_validate(raw["request"]["inputs"]).to_input()
    return SummaryCase(
        inputs, ProjectSummaryExpectation.model_validate_json(_read_expectation(path))
    )


def _read_json(path: Path) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return body


def _read_expectation(path: Path) -> str:
    """케이스 옆 `expect/` 의 같은 이름 파일 본문입니다.

    Raises:
        ValidationError: 읽는 쪽 모델이 모르는 키나 값이 있습니다.
    """
    return (path.parent / _EXPECT / path.name).read_text(encoding="utf-8")


def _to_relation_input(
    meeting: MeetingInputDto, snapshot: ProjectSnapshotDto, candidates: dict[str, list[str]]
) -> ProjectRelationInputDto:
    """명제마다 적힌 후보를 순서대로 싣습니다. 현재가 아닌 항목은 제품 색인처럼 후보에서 뺍니다.

    도착 항목은 명제 순으로 후보를 이어 처음 나온 것만 남긴 순서이고, 저장 관계는 도착 항목끼리의 것만 둡니다.

    Raises:
        KeyError: 후보가 스냅숏에 없는 항목을 가리킵니다.
    """
    items = {item.reference.id: item for item in snapshot.items}
    sources = tuple(
        ProjectRelationSourceDto(
            proposal.reference,
            tuple(
                items[parse_tsid(item_id)].reference
                for item_id in candidates.get(str(proposal.reference.id), [])
                if items[parse_tsid(item_id)].current
            ),
        )
        for proposal in meeting.current_items
    )
    order: dict[ApprovedReferenceDto, ApprovedItemDto] = {}
    for source in sources:
        for reference in source.candidates:
            order.setdefault(reference, items[reference.id])
    relations = tuple(
        relation
        for relation in snapshot.relations
        if {relation.source, relation.target} <= order.keys()
    )
    return ProjectRelationInputDto(meeting, sources, tuple(order.values()), relations)
