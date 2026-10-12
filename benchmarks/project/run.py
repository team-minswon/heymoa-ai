"""프로젝트 관계 케이스 하나를 운영과 같은 순서로 돌립니다.

회의 → 프로젝트 관계는 RELATIONS 의 호출(`generate_project_relation_drafts`)과 프로젝트 선별
(`screen_project_relations`)을 떼어 부릅니다. 후보 수집은 케이스가 고정합니다.
"""

from benchmarks.project.cases import RelationCase
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import ProjectRelationGenerator
from heymoa.application.services.meeting_analysis.relations.generation import (
    generate_project_relation_drafts,
)
from heymoa.application.services.meeting_analysis.relations.project_relations import (
    ProjectRelationScreening,
    screen_project_relations,
)

__all__ = ["relate"]


async def relate(
    case: RelationCase, generator: ProjectRelationGenerator, run_id: Tsid
) -> ProjectRelationScreening:
    """운영의 셋째 호출을 그대로 부르고 제품 선별로 거릅니다."""
    drafts = await generate_project_relation_drafts(generator, case.inputs, run_id)
    return screen_project_relations(case.inputs, drafts)
