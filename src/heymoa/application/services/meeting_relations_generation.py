"""RELATIONS 영역 안의 세 호출(관계 → 담당·기한 → 프로젝트 대비)과 그 초안의 선별입니다.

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
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDrafts,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingGenerator,
    ProjectRelationGenerator,
    ProjectRelationTargets,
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
from heymoa.application.services.meeting_references import RelationScreening, screen_relations

__all__ = [
    "RelationsDrafts",
    "generate_project_relation_drafts",
    "generate_relations_drafts",
    "screen_relations_drafts",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RelationsDrafts:
    """RELATIONS 영역의 세 호출이 낸 초안입니다. 선별 전이라 참조는 아직 라벨·번호입니다."""

    relations: RelationDrafts | EvaluationDrafts
    """생성기가 다른 영역의 결과를 돌려주면 평가 초안이 옵니다. 선별이 거절합니다."""
    assignments: AssignmentDrafts
    project: ProjectRelationInput
    project_relations: ProjectRelationDrafts


async def generate_relations_drafts(
    generator: MeetingGenerator,
    projects: ProjectRelationTargets,
    job: MeetingAnalysisJob,
    assignment_window: int,
) -> RelationsDrafts:
    """세 호출을 차례로 부릅니다. 현재 할 일이나 도착 항목이 없으면 그 호출은 건너뜁니다.

    회의 관계는 영역의 필수 결과입니다. 담당·기한이나 프로젝트 대비 실패는 빈 초안으로 줄여 이미 만든
    관계와 그 위의 요약을 유지합니다.
    """
    relations = await generator.generate_region(job.inputs, AnalysisRegion.RELATIONS, job.run_id)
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
    """세 초안을 입력의 참조로 해석해 한 결과로 합칩니다. 버린 판정은 사유와 함께 로그로 남깁니다.

    Raises:
        ValueError: 관계 호출이 관계 초안이 아닌 것을 돌려줬을 때.
    """
    if isinstance(drafts.relations, EvaluationDrafts):
        raise ValueError("요청 영역과 생성 결과가 다릅니다")
    relations = screen_relations(job.inputs, drafts.relations)
    assignments = screen_assignments(job.inputs, drafts.assignments)
    project = screen_project_relations(drafts.project, drafts.project_relations)
    _report_dropped(job, relations, assignments, project)
    return replace(
        relations.result,
        assignments=assignments.assignments,
        project_relations=project.relations,
        task_changes=project.task_changes,
    )


def _report_dropped(
    job: MeetingAnalysisJob,
    relations: RelationScreening,
    assignments: AssignmentScreening,
    project: ProjectRelationScreening,
) -> None:
    """버린 판정을 호출마다 사유와 함께 로그로 남깁니다. 응답 본문은 싣지 않습니다."""
    if relations.merged or relations.dropped:
        logger.warning(
            "회의 관계 선별: run_id=%s merged=%d dropped=%d reasons=%s",
            job.run_id,
            relations.merged,
            len(relations.dropped),
            [f"{item.kind}: {item.reason}" for item in relations.dropped],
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
