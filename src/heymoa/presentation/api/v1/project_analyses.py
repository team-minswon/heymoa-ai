import logging

from fastapi import Response, status
from fastapi.exceptions import RequestValidationError

from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest
from heymoa.application.dto.project_analysis.run import ProjectRunStatus
from heymoa.application.services.boundaries import translates
from heymoa.application.services.project_execution import ProjectExecution
from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import (
    BackgroundRunsDep,
    ProjectAnalysisDep,
    TrustedOriginsDep,
)
from heymoa.presentation.handlers import ProjectAnalysisUnavailableError
from heymoa.presentation.schemas.errors import ErrorResponse
from heymoa.presentation.schemas.project_analysis import (
    CreateProjectAnalysisRequest,
    ProjectAnalysisResponse,
)

__all__ = ["router"]

logger = logging.getLogger(__name__)
router = internal_router(tags=["ProjectAnalyses"])

_unavailable_on_failure = translates({Exception: ProjectAnalysisUnavailableError})
"""계약이 접수 기록의 조회·복원·저장 실패를 모두 503 으로 정했습니다. 충돌(409)은 우리 예외라 그대로 갑니다."""


@router.post(
    "/project-analyses",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createProjectAnalysis",
    summary="프로젝트 비교·개념 요약 접수와 보관 결과 재전달",
    responses={
        200: {"model": ProjectAnalysisResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_project_analysis(
    payload: CreateProjectAnalysisRequest,
    origins: TrustedOriginsDep,
    project: ProjectAnalysisDep,
    analyses: BackgroundRunsDep,
    response: Response,
) -> ProjectAnalysisResponse:
    # 접수 전 검증부터 응답 상태·실행 예약까지의 순서를 한 경계에서 유지합니다.
    url = str(payload.callback_url)
    target = origins.target_for(url) if origins.trusts(url) else None
    try:
        if target is None:
            raise ValueError("허용된 callback 출처가 아닙니다.")
        request = payload.to_request(target)
    except ValueError as error:
        raise RequestValidationError(
            [{"loc": ("body",), "msg": str(error), "type": "value_error"}]
        ) from error
    run = await _unavailable_on_failure(project.accept)(request)
    receipt = ProjectAnalysisResponse.of(run)
    logger.info(
        "프로젝트 분석 접수 상태: request_id=%s run_id=%s status=%s",
        run.request_id,
        run.run_id,
        run.status.value,
    )
    if run.status is ProjectRunStatus.TERMINAL:
        response.status_code = status.HTTP_200_OK
    # 200 본문에는 생성 결과가 없으므로 종결된 요청도 보관 callback을 다시 보냅니다.
    analyses.start(_execute(project, request), name=f"project-analysis:{request.request_id}")
    return receipt


async def _execute(project: ProjectExecution, request: ProjectAnalysisRequest) -> None:
    try:
        await project.execute(request)
    except Exception as error:
        # 응답 후 실패는 같은 POST로 관측·복구합니다. 원본과 자격 증명은 남기지 않습니다.
        logger.error(
            "프로젝트 분석 백그라운드 처리 실패: request_id=%s error=%s",
            request.request_id,
            type(error).__name__,
        )
