from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDrafts
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDrafts,
    ProjectRelationInput,
)
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelations

__all__ = ["RelationsDrafts"]


@dataclass(frozen=True, slots=True)
class RelationsDrafts:
    """RELATIONS 영역의 세 갈래가 낸 결과입니다. 담당·기한과 프로젝트 대비는 선별 전이라 아직 번호입니다."""

    relations: RefinedRelations
    assignments: AssignmentDrafts
    project: ProjectRelationInput
    project_relations: ProjectRelationDrafts
