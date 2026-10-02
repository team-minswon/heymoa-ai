"""RELATIONS 영역 안의 세 단계(관계 다듬기 → 담당·기한 → 프로젝트 대비)와 그 초안의 선별입니다.

영역을 한 번 시도하고 실패를 영역 실패로 옮기는 일은 `MeetingGeneration` 이 합니다. 여기는 영역 하나
안에서 무엇을 어떤 순서로 부르고 어떻게 거르는지만 둡니다.
"""

import logging
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDrafts
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDrafts,
    ProjectRelationInput,
)
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelations
from heymoa.application.dto.meeting_analysis.result import RelationResult
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingGenerator,
    ProjectRelationGenerator,
    ProjectRelationTargets,
    RelationRefiner,
)
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.meeting_assignments import (
    AssignmentScreening,
    screen_assignments,
    select_assignment_windows,
)
from heymoa.application.services.meeting_project_relations import (
    ProjectRelationScreening,
    screen_project_relations,
)

__all__ = [
    "RelationsDrafts",
    "generate_project_relation_drafts",
    "generate_relations_drafts",
    "screen_relations_drafts",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RelationsDrafts:
    """RELATIONS 영역의 세 단계가 낸 결과입니다. 담당·기한과 프로젝트 대비는 선별 전이라 아직 번호입니다."""

    relations: RefinedRelations
    assignments: AssignmentDrafts
    project: ProjectRelationInput
    project_relations: ProjectRelationDrafts


async def generate_relations_drafts(
    generator: MeetingGenerator,
    refiner: RelationRefiner,
    projects: ProjectRelationTargets,
    job: MeetingAnalysisJob,
    assignment_window: int,
) -> RelationsDrafts:
    """세 단계를 차례로 부릅니다. 현재 할 일이나 도착 항목이 없으면 그 호출은 건너뜁니다.

    회의 관계는 영역의 필수 결과입니다. 담당·기한이나 프로젝트 대비 실패는 빈 초안으로 줄여 이미 만든
    관계와 그 위의 요약을 유지합니다.
    """
    relations = await refiner.refine_relations(job.inputs, job.run_id)
    assignments = await _generate_assignments(generator, job, assignment_window)
    project, project_relations = await _generate_project_relations(generator, projects, job)
    return RelationsDrafts(relations, assignments, project, project_relations)


async def _generate_assignments(
    generator: MeetingGenerator, job: MeetingAnalysisJob, assignment_window: int
) -> AssignmentDrafts:
    windows = select_assignment_windows(job.inputs, assignment_window)
    if not windows.windows:
        return AssignmentDrafts(())
    try:
        return await generator.generate_assignments(windows, job.run_id)
    except Exception as error:
        _report_optional_failure(job, "assignments", error)
        return AssignmentDrafts(())


async def _generate_project_relations(
    generator: MeetingGenerator, projects: ProjectRelationTargets, job: MeetingAnalysisJob
) -> tuple[ProjectRelationInput, ProjectRelationDrafts]:
    project = ProjectRelationInput(job.inputs, (), (), ())
    stage = "project_targets"
    try:
        project = await projects.collect_targets(job.reader, job.inputs)
        stage = "project_relations"
        drafts = await generate_project_relation_drafts(generator, project, job.run_id)
        return project, drafts
    except Exception as error:
        _report_optional_failure(job, stage, error)
        return project, ProjectRelationDrafts((), ())


def _report_optional_failure(job: MeetingAnalysisJob, stage: str, error: Exception) -> None:
    logger.warning(
        "회의 선택 분석 실패: run_id=%s stage=%s exception_type=%s %s",
        job.run_id,
        stage,
        type(error).__name__,
        failure_where(error),
    )


async def generate_project_relation_drafts(
    generator: ProjectRelationGenerator, project: ProjectRelationInput, run_id: Tsid
) -> ProjectRelationDrafts:
    """프로젝트 대비 호출입니다. 도착 항목이 없으면 모델을 부르지 않고 빈 초안입니다."""
    if not project.targets:
        return ProjectRelationDrafts((), ())
    return await generator.generate_project_relations(project, run_id)


def screen_relations_drafts(job: MeetingAnalysisJob, drafts: RelationsDrafts) -> RelationResult:
    """담당·기한과 프로젝트 대비 초안을 입력의 참조로 해석해 관계와 한 결과로 합칩니다.

    버린 판정은 사유와 함께 로그로 남깁니다.
    """
    relations = drafts.relations
    assignments = screen_assignments(job.inputs, drafts.assignments)
    project = screen_project_relations(drafts.project, drafts.project_relations)
    _report_dropped(job, relations, assignments, project)
    return replace(
        RelationResult((), relations.relations),
        assignments=assignments.assignments,
        project_relations=project.relations,
        task_changes=project.task_changes,
    )


def _report_dropped(
    job: MeetingAnalysisJob,
    relations: RefinedRelations,
    assignments: AssignmentScreening,
    project: ProjectRelationScreening,
) -> None:
    """다듬기 수와 버린 판정을 호출마다 로그로 남깁니다. 응답 본문은 싣지 않습니다."""
    report = relations.report
    logger.info(
        "회의 관계 다듬기: run_id=%s relations=%d inherited=%d cut=%d changed=%d filled=%d "
        "clusters=%d largest=%d calls=%d failed=%d dropped=%d ledger_failed=%s",
        job.run_id,
        len(relations.relations),
        report.inherited,
        report.cut,
        report.changed,
        report.filled,
        len(report.cluster_sizes),
        max(report.cluster_sizes, default=0),
        report.calls,
        len(report.failures),
        report.dropped,
        report.ledger_failed,
    )
    if assignments.dropped:
        logger.warning(
            "회의 담당·기한 선별: run_id=%s dropped=%d reasons=%s",
            job.run_id,
            len(assignments.dropped),
            [f"T{item.action_item or '?'}: {item.reason}" for item in assignments.dropped],
        )
    if project.dropped:
        logger.warning(
            "회의 프로젝트 대비 선별: run_id=%s dropped=%d reasons=%s",
            job.run_id,
            len(project.dropped),
            [f"{item.kind}: {item.reason}" for item in project.dropped],
        )
