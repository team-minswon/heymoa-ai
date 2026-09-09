import logging

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectPurpose,
)
from heymoa.application.dto.project_analysis.links import CrossProjectLinks
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingReadiness
from heymoa.application.interfaces.project_analysis import ProjectGenerator
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.project_references import (
    validate_cross_project_links,
    validate_project_comparison,
    validate_project_summary,
)

__all__ = ["ProjectGeneration"]

logger = logging.getLogger(__name__)


class ProjectGeneration:
    def __init__(self, readiness: MeetingReadiness, generator: ProjectGenerator) -> None:
        self._readiness = readiness
        self._generator = generator

    async def generate(
        self, job: ProjectAnalysisJob
    ) -> ProjectComparison | ProjectSummary | CrossProjectLinks | ProjectFailure:
        inputs = job.request.inputs
        # 여러 프로젝트를 읽을 때도 하나라도 불완전하면 전체를 완전한 성공으로 돌려주지 않습니다.
        if any(not snapshot.complete or not snapshot.consistent for snapshot in inputs.snapshots):
            return ProjectFailure(
                "NEW_SOURCE_REQUIRED", "프로젝트 승인본의 완전하고 일관된 원본이 필요합니다."
            )
        if inputs.meeting is not None:
            failure = await self._readiness.find_failure(inputs.meeting)
            if failure is not None:
                return ProjectFailure(failure.code, failure.detail)
        stage = "generation"
        try:
            generated = await self._generate(job.request.purpose, inputs, job.run_id)
            stage = "validation"
            return _validate(inputs, generated)
        except TimeoutError as error:
            return self._failure(job, stage, error, "GENERATION_TIMEOUT")
        except ProjectInputTooLargeError as error:
            return self._failure(job, stage, error, "INPUT_TOO_LARGE")
        except ValueError as error:
            return self._failure(job, stage, error, "INVALID_OUTPUT")
        except Exception as error:
            return self._failure(job, stage, error, "GENERATION_FAILED")

    async def _generate(
        self, purpose: ProjectPurpose, inputs: ProjectInput, run_id: Tsid
    ) -> ProjectComparison | ProjectSummary | CrossProjectLinks:
        """목적마다 생성 하나입니다. 설명할 원본이 없는 요약은 모델을 부르지 않고 불가 사유를 냅니다."""
        if purpose is ProjectPurpose.COMPARISON:
            return await self._generator.compare(inputs, run_id)
        if purpose is ProjectPurpose.CROSS_PROJECT_LINKS:
            return await self._generator.link(inputs, run_id)
        if not (inputs.project.description or "").strip() and not inputs.project.current_items:
            return ProjectSummary((), "프로젝트 설명·현재 승인본", "설명할 원본 근거가 없습니다.")
        return await self._generator.summarize(inputs.project, run_id)

    def _failure(
        self, job: ProjectAnalysisJob, stage: str, error: Exception, code: str
    ) -> ProjectFailure:
        logger.warning(
            "프로젝트 분석 실패: run_id=%s purpose=%s stage=%s code=%s error_type=%s",
            job.run_id,
            job.request.purpose.value,
            stage,
            code,
            type(error).__name__,
        )
        return ProjectFailure(code, "프로젝트 분석을 완료하지 못했습니다.")


def _validate(
    inputs: ProjectInput, result: ProjectComparison | ProjectSummary | CrossProjectLinks
) -> ProjectComparison | ProjectSummary | CrossProjectLinks:
    if isinstance(result, ProjectComparison):
        return validate_project_comparison(inputs, result)
    if isinstance(result, CrossProjectLinks):
        return validate_cross_project_links(inputs, result)
    return validate_project_summary(inputs.project, result)
