"""프로젝트 두 자리의 케이스 하나를 운영과 같은 순서로 돌립니다.

회의 → 프로젝트 관계는 RELATIONS 셋째 갈래의 호출(`generate_project_relation_drafts`)과
`screen_relations_drafts` 의 프로젝트 선별만 떼어 부릅니다. 앞 두 호출(회의 관계·담당)은 이 자리가 재는 것이 아니고, 후보 수집은 케이스가
고정합니다. 프로젝트 개념 요약은 `ProjectGenerationService` 을 그대로 불러, 불완전한 스냅숏·설명할 원본 없음처럼
모델을 부르지 않고 끝나는 경우도 운영과 같은 결과를 냅니다.
"""

from benchmarks.project.cases import RelationCase, SummaryCase
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectAnalysisRequestDto,
    ProjectFailureDto,
    ProjectPurpose,
)
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import ProjectRelationGenerator
from heymoa.application.interfaces.project_analysis import ProjectGenerator
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.relations.generation import (
    generate_project_relation_drafts,
)
from heymoa.application.services.meeting_analysis.relations.project_relations import (
    ProjectRelationScreening,
    screen_project_relations,
)
from heymoa.application.services.project_analysis.project_generation_service import (
    ProjectGenerationService,
)

__all__ = ["relate", "summarize"]

_CALLBACK = CallbackTarget("http://server.benchmark/callback", None)
"""요약 요청이 요구하는 알림 주소입니다. 생성은 이것을 읽지 않습니다."""

_INPUT_VERSION = "benchmark"


async def relate(
    case: RelationCase, generator: ProjectRelationGenerator, run_id: Tsid
) -> ProjectRelationScreening:
    """운영의 셋째 호출을 그대로 부르고 제품 선별로 거릅니다."""
    drafts = await generate_project_relation_drafts(generator, case.inputs, run_id)
    return screen_project_relations(case.inputs, drafts)


async def summarize(
    case: SummaryCase, generator: ProjectGenerator, run_id: Tsid
) -> ProjectSummaryDto | ProjectFailureDto:
    """운영 생성 단계를 그대로 부릅니다. 생성·검증 실패는 운영처럼 실패 코드로 돌아옵니다."""
    request = ProjectAnalysisRequestDto(
        run_id, ProjectPurpose.CONCEPT_SUMMARY, case.inputs, _CALLBACK
    )
    job = ProjectAnalysisJobDto(request, run_id, _INPUT_VERSION)
    return await ProjectGenerationService(generator).generate(job)
