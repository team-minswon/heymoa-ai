from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)

__all__ = ["RelationsDraftsDto"]


@dataclass(frozen=True, slots=True)
class RelationsDraftsDto:
    """RELATIONS 영역의 두 갈래가 낸 결과입니다. 선별 전이라 아직 번호입니다."""

    assignments: AssignmentDraftsDto
    project: ProjectRelationInputDto
    project_relations: ProjectRelationDraftsDto
