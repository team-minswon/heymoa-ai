"""ITEM_ENRICHMENT(담당·기한)와 RELATIONS(프로젝트 대비) 영역의 모델 호출과 그 초안의 선별입니다.

영역을 한 번 시도하고 실패를 영역 실패로 옮기는 일은 `MeetingGenerationService` 이 합니다. 여기는 영역 하나
안에서 무엇을 부르고 어떻게 거르는지만 둡니다.
"""

import logging

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    ItemEnrichmentResultDto,
    RelationResultDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    AssignmentGenerator,
    ProjectRelationGenerator,
    ProjectRelationTargets,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.meeting_analysis.relations.assignments import (
    screen_assignments,
    select_assignment_windows,
)
from heymoa.application.services.meeting_analysis.relations.project_relations import (
    screen_project_relations,
)

__all__ = [
    "generate_assignment_drafts",
    "generate_project_drafts",
    "generate_project_relation_drafts",
    "screen_item_enrichment",
    "screen_project_comparison",
]

logger = logging.getLogger(__name__)


async def generate_assignment_drafts(
    generator: AssignmentGenerator, job: MeetingAnalysisJobDto, assignment_window: int
) -> AssignmentDraftsDto:
    """할 일 인용 발화 창마다 담당·기한을 묻습니다. 현재 할 일이 없으면 부르지 않고, 실패는 빈 초안입니다."""
    windows = select_assignment_windows(job.inputs, assignment_window)
    if not windows.windows:
        return AssignmentDraftsDto(())
    try:
        return await generator.generate_assignments(windows, job.run_id)
    except Exception as error:
        _report_optional_failure(job, "assignments", error)
        return AssignmentDraftsDto(())


async def generate_project_drafts(
    generator: ProjectRelationGenerator,
    projects: ProjectRelationTargets,
    job: MeetingAnalysisJobDto,
) -> tuple[ProjectRelationInputDto, ProjectRelationDraftsDto]:
    """프로젝트 항목을 모아 대비합니다. 모으기·대비 실패는 빈 초안입니다."""
    project = ProjectRelationInputDto(job.inputs, (), (), ())
    stage = "project_targets"
    try:
        project = await projects.collect_targets(job.reader, job.inputs)
        stage = "project_relations"
        drafts = await generate_project_relation_drafts(generator, project, job.run_id)
        return project, drafts
    except Exception as error:
        _report_optional_failure(job, stage, error)
        return project, ProjectRelationDraftsDto((), ())


def _report_optional_failure(job: MeetingAnalysisJobDto, stage: str, error: Exception) -> None:
    logger.warning(
        "회의 선택 분석 실패: run_id=%s stage=%s exception_type=%s %s",
        job.run_id,
        stage,
        type(error).__name__,
        failure_where(error),
    )


async def generate_project_relation_drafts(
    generator: ProjectRelationGenerator, project: ProjectRelationInputDto, run_id: Tsid
) -> ProjectRelationDraftsDto:
    """프로젝트 대비 호출입니다. 도착 항목이 없으면 모델을 부르지 않고 빈 초안입니다."""
    if not project.targets:
        return ProjectRelationDraftsDto((), ())
    return await generator.generate_project_relations(project, run_id)


def screen_item_enrichment(
    job: MeetingAnalysisJobDto, drafts: AssignmentDraftsDto
) -> ItemEnrichmentResultDto:
    """담당·기한 초안을 입력의 참조로 해석합니다. 버린 판정은 사유와 함께 로그로 남깁니다."""
    assignments = screen_assignments(job.inputs, drafts)
    if assignments.dropped:
        logger.warning(
            "회의 담당·기한 선별: run_id=%s dropped=%d reasons=%s",
            job.run_id,
            len(assignments.dropped),
            [f"T{item.action_item or '?'}: {item.reason}" for item in assignments.dropped],
        )
    return ItemEnrichmentResultDto(assignments.assignments)


def screen_project_comparison(
    job: MeetingAnalysisJobDto,
    project: ProjectRelationInputDto,
    drafts: ProjectRelationDraftsDto,
) -> RelationResultDto:
    """프로젝트 대비 초안을 입력의 참조로 해석합니다. 버린 판정은 사유와 함께 로그로 남깁니다."""
    screening = screen_project_relations(project, drafts)
    if screening.dropped:
        logger.warning(
            "회의 프로젝트 대비 선별: run_id=%s dropped=%d reasons=%s",
            job.run_id,
            len(screening.dropped),
            [f"{item.kind}: {item.reason}" for item in screening.dropped],
        )
    return RelationResultDto(screening.relations, screening.task_changes)
