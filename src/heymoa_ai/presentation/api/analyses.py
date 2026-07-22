from fastapi import Request, status

from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.schemas.analyses import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
)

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
    await request.app.state.queue.enqueue(payload.to_job())
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
