import logging

from fastapi import Request, status

from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.schemas.analyses import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
)

logger = logging.getLogger(__name__)

router = internal_router(tags=["Analyses"])


@router.post(
    "/analyses",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnalysisAcceptedResponse,
    operation_id="createAnalysis",
    summary="분석 잡 접수",
)
async def create_analysis(
    payload: CreateAnalysisRequest, request: Request
) -> AnalysisAcceptedResponse:
    # 접수 시각과 완료 로그의 소요를 빼면 큐에서 얼마나 기다렸는지 나옵니다.
    logger.info(
        "분석을 접수했습니다: analysis_id=%s note_id=%s segments=%d",
        payload.analysisId,
        payload.noteId,
        len(payload.segments),
    )
    await request.app.state.queue.enqueue(payload.to_job())
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
