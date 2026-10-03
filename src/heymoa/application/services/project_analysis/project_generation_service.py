import logging

from heymoa.application.dto.project_analysis.job import ProjectAnalysisJobDto, ProjectFailureDto
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.interfaces.project_analysis import ProjectGenerator
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.failure_sites import failure_where

__all__ = ["ProjectGenerationService"]

logger = logging.getLogger(__name__)


class ProjectGenerationService:
    def __init__(self, generator: ProjectGenerator) -> None:
        self._generator = generator

    async def generate(self, job: ProjectAnalysisJobDto) -> ProjectSummaryDto | ProjectFailureDto:
        project = job.request.inputs.project
        if not project.complete or not project.consistent:
            return ProjectFailureDto(
                "NEW_SOURCE_REQUIRED", "프로젝트 승인본의 완전하고 일관된 원본이 필요합니다."
            )
        try:
            return await self._summarize(job)
        except TimeoutError as error:
            return self._failure(job, error, "GENERATION_TIMEOUT")
        except ProjectInputTooLargeError as error:
            return self._failure(job, error, "INPUT_TOO_LARGE")
        except ValueError as error:
            return self._failure(job, error, "INVALID_OUTPUT")
        except Exception as error:
            return self._failure(job, error, "GENERATION_FAILED")

    async def _summarize(self, job: ProjectAnalysisJobDto) -> ProjectSummaryDto:
        """설명할 원본이 없는 요약은 모델을 부르지 않고 불가 사유를 냅니다."""
        project = job.request.inputs.project
        if not (project.description or "").strip() and not project.current_items:
            return ProjectSummaryDto(
                (), "프로젝트 설명·현재 승인본", "설명할 원본 근거가 없습니다."
            )
        return await self._generator.summarize(project, job.run_id)

    def _failure(
        self, job: ProjectAnalysisJobDto, error: Exception, code: str
    ) -> ProjectFailureDto:
        logger.warning(
            "프로젝트 분석 실패: run_id=%s purpose=%s stage=generation code=%s error_type=%s %s",
            job.run_id,
            job.request.purpose.value,
            code,
            type(error).__name__,
            failure_where(error),
        )
        return ProjectFailureDto(code, "프로젝트 분석을 완료하지 못했습니다.")
