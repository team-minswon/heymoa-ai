import logging

from fastapi import BackgroundTasks, Response, status
from fastapi.exceptions import RequestValidationError

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.run import (
    MeetingNoteDeletedError,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.services.meeting_execution import MeetingExecution
from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import MeetingAnalysisDep, TrustedOriginsDep
from heymoa.presentation.handlers import MeetingAnalysisUnavailableError
from heymoa.presentation.schemas.errors import ErrorResponse
from heymoa.presentation.schemas.meeting_analysis import (
    CreateMeetingAnalysisRequest,
    MeetingAnalysisResponse,
)

__all__ = ["router"]

logger = logging.getLogger(__name__)
router = internal_router(tags=["MeetingAnalyses"])


@router.post(
    "/meeting-analyses",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createMeetingAnalysis",
    summary="회의 명제 분석 접수와 보관 결과 재전달",
    responses={
        200: {"model": MeetingAnalysisResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_meeting_analysis(
    payload: CreateMeetingAnalysisRequest,
    origins: TrustedOriginsDep,
    meeting: MeetingAnalysisDep,
    background: BackgroundTasks,
    response: Response,
) -> MeetingAnalysisResponse:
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
    try:
        run = await meeting.accept(request)
        receipt = MeetingAnalysisResponse.of(run)
    except MeetingRunConflictError as error:
        logger.info("회의 분석 접수 충돌: request_id=%s reason=%s", request.request_id, error)
        raise
    except Exception as error:
        logger.warning(
            "회의 분석 접수 실패: request_id=%s error=%s",
            request.request_id,
            type(error).__name__,
        )
        raise MeetingAnalysisUnavailableError() from error
    logger.info(
        "회의 분석 접수 상태: request_id=%s run_id=%s status=%s",
        run.request_id,
        run.run_id,
        run.status.value,
    )
    if run.status is MeetingRunStatus.TERMINAL:
        response.status_code = status.HTTP_200_OK
    # 200 본문에는 생성 결과가 없으므로 종결된 요청도 보관 callback을 다시 보냅니다.
    background.add_task(_execute, meeting, request)
    return receipt


async def _execute(meeting: MeetingExecution, request: MeetingAnalysisRequest) -> None:
    try:
        await meeting.execute(request)
    except MeetingNoteDeletedError:
        logger.info("지운 노트라 회의 분석을 실행하지 않습니다: request_id=%s", request.request_id)
    except Exception as error:
        # 응답 후 실패는 같은 POST로 관측·복구합니다. 원본과 자격 증명은 남기지 않습니다.
        logger.error(
            "회의 분석 백그라운드 처리 실패: request_id=%s error=%s",
            request.request_id,
            type(error).__name__,
        )
