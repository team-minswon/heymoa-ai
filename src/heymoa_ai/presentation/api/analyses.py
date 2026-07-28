import logging

from fastapi import status
from fastapi.exceptions import RequestValidationError

from heymoa_ai.infrastructure.heymoa_server.origin import same_origin
from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.deps import QueueDep, SettingsDep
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
    payload: CreateAnalysisRequest, settings: SettingsDep, queue: QueueDep
) -> AnalysisAcceptedResponse:
    # **callbackUrl은 요청이 주는 값입니다.** scheme·netloc은 pydantic이 봤지만 origin까지는
    # settings가 필요해 여기서 봅니다. 신뢰 origin이 아니면 회의 요약이 임의 서버로 발송되므로
    # (APP-160), 분석을 시작하기 전에 막습니다. RequestValidationError로 던져 pydantic 검증과
    # 같은 400(INVALID_REQUEST) 응답으로 나갑니다.
    if not same_origin(payload.callbackUrl, settings.heymoa_server_base_url):
        raise RequestValidationError(
            [
                {
                    "loc": ("body", "callbackUrl"),
                    "msg": "heymoa-server origin이 아니다",
                    "type": "value_error",
                }
            ]
        )
    # 접수 시각과 완료 로그의 소요를 빼면 큐에서 얼마나 기다렸는지 나옵니다.
    job = payload.to_job()
    logger.info(
        "분석을 접수했습니다: analysis_id=%s note_id=%s segments=%d",
        payload.analysisId,
        payload.noteId,
        len(job.segments),
    )
    # **버린 행은 반드시 남깁니다.** 조용히 버리면 요약이 왜 짧은지 나중에 못 밝힙니다.
    # 사유별 개수만 남기고 본문은 남기지 않습니다 — 전사는 개인정보입니다.
    if dropped := payload.dropped():
        logger.warning(
            "쓸 수 없는 전사 행을 버렸습니다: analysis_id=%s dropped=%d %s",
            payload.analysisId,
            sum(dropped.values()),
            dict(dropped),
        )
    await queue.enqueue(job)
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
