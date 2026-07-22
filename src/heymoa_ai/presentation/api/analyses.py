from fastapi import APIRouter, Request, status

from heymoa_ai.presentation.errors import VALIDATION_RESPONSE
from heymoa_ai.presentation.schemas.analyses import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
)

router = APIRouter(prefix="/internal/v1", tags=["Analyses"])


@router.post(
    "/analyses",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnalysisAcceptedResponse,
    responses=VALIDATION_RESPONSE,
    summary="분석 잡 접수",
)
async def create_analysis(
    payload: CreateAnalysisRequest, request: Request
) -> AnalysisAcceptedResponse:
    await request.app.state.queue.enqueue(payload.to_job())
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
