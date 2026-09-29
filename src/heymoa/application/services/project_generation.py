import logging

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJob, ProjectFailure
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.interfaces.project_analysis import ProjectGenerator
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.project_references import validate_project_summary

__all__ = ["ProjectGeneration"]

logger = logging.getLogger(__name__)


class ProjectGeneration:
    def __init__(self, generator: ProjectGenerator) -> None:
        self._generator = generator

    async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
        project = job.request.inputs.project
        if not project.complete or not project.consistent:
            return ProjectFailure(
                "NEW_SOURCE_REQUIRED", "프로젝트 승인본의 완전하고 일관된 원본이 필요합니다."
            )
        stage = "generation"
        try:
            generated = await self._summarize(job)
            stage = "validation"
            return validate_project_summary(project, generated)
        except TimeoutError as error:
            return self._failure(job, stage, error, "GENERATION_TIMEOUT")
        except ProjectInputTooLargeError as error:
            return self._failure(job, stage, error, "INPUT_TOO_LARGE")
        except ValueError as error:
            return self._failure(job, stage, error, "INVALID_OUTPUT")
        except Exception as error:
            return self._failure(job, stage, error, "GENERATION_FAILED")

    async def _summarize(self, job: ProjectAnalysisJob) -> ProjectSummary:
        """설명할 원본이 없는 요약은 모델을 부르지 않고 불가 사유를 냅니다."""
        project = job.request.inputs.project
        if not (project.description or "").strip() and not project.current_items:
            return ProjectSummary((), "프로젝트 설명·현재 승인본", "설명할 원본 근거가 없습니다.")
        return await self._generator.summarize(project, job.run_id)

    def _failure(
        self, job: ProjectAnalysisJob, stage: str, error: Exception, code: str
    ) -> ProjectFailure:
        logger.warning(
            "프로젝트 분석 실패: run_id=%s purpose=%s stage=%s code=%s error_type=%s %s",
            job.run_id,
            job.request.purpose.value,
            stage,
            code,
            type(error).__name__,
            failure_where(error),
        )
        return ProjectFailure(code, "프로젝트 분석을 완료하지 못했습니다.")
