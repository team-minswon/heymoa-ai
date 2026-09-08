import logging

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectPurpose,
)
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.interfaces.meeting_analysis import MeetingReadiness
from heymoa.application.interfaces.project_analysis import ProjectGenerator
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.project_references import (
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
    ) -> ProjectComparison | ProjectSummary | ProjectFailure:
        inputs = job.request.inputs
        if not inputs.project.complete or not inputs.project.consistent:
            return ProjectFailure(
                "NEW_SOURCE_REQUIRED", "프로젝트 승인본의 완전하고 일관된 원본이 필요합니다."
            )
        if inputs.meeting is not None:
            failure = await self._readiness.find_failure(inputs.meeting)
            if failure is not None:
                return ProjectFailure(failure.code, failure.detail)
        stage = "generation"
        try:
            if job.request.purpose is ProjectPurpose.COMPARISON:
                comparison = await self._generator.compare(inputs, job.run_id)
                stage = "validation"
                return validate_project_comparison(inputs, comparison)
            if not (inputs.project.description or "").strip() and not inputs.project.current_items:
                return ProjectSummary(
                    (), "프로젝트 설명·현재 승인본", "설명할 원본 근거가 없습니다."
                )
            summary = await self._generator.summarize(inputs.project, job.run_id)
            stage = "validation"
            return validate_project_summary(inputs.project, summary)
        except TimeoutError as error:
            return self._failure(job, stage, error, "GENERATION_TIMEOUT")
        except ProjectInputTooLargeError as error:
            return self._failure(job, stage, error, "INPUT_TOO_LARGE")
        except ValueError as error:
            return self._failure(job, stage, error, "INVALID_OUTPUT")
        except Exception as error:
            return self._failure(job, stage, error, "GENERATION_FAILED")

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
