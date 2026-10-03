from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelationsDto

__all__ = ["RelationsDraftsDto"]


@dataclass(frozen=True, slots=True)
class RelationsDraftsDto:
    """RELATIONS 영역의 세 갈래가 낸 결과입니다. 담당·기한과 프로젝트 대비는 선별 전이라 아직 번호입니다."""

    relations: RefinedRelationsDto
    assignments: AssignmentDraftsDto
    project: ProjectRelationInputDto
    project_relations: ProjectRelationDraftsDto
