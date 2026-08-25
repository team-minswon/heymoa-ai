"""분석 접수. 202로 끊고 결과는 callback으로 보냅니다."""

import logging

from fastapi import BackgroundTasks, status
from fastapi.exceptions import RequestValidationError

from heymoa.presentation.api.v1.router import internal_router
from heymoa.presentation.dependencies import AnalyzeDep, TrustedOriginsDep
from heymoa.presentation.schemas.analysis import AnalysisAcceptedResponse, CreateAnalysisRequest

__all__ = ["router"]

logger = logging.getLogger(__name__)

router = internal_router(tags=["Analyses"])


@router.post(
    "/analyses",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createAnalysis",
    summary="분석 잡 접수",
)
async def create_analysis(
    payload: CreateAnalysisRequest,
    origins: TrustedOriginsDep,
    analyze: AnalyzeDep,
    background: BackgroundTasks,
) -> AnalysisAcceptedResponse:
    # **callbackUrl은 요청이 주는 값입니다.** 신뢰하는 출처가 아니면 회의 요약이 임의
    # 서버로 발송되므로 분석을 시작하기 전에 막습니다. 검증 실패와 같은 400으로 나갑니다.
    callback_url = str(payload.callback_url)
    target = origins.target_for(callback_url) if origins.trusts(callback_url) else None
    if target is None:
        raise RequestValidationError(
            [
                {
                    "loc": ("body", "callbackUrl"),
                    "msg": "heymoa-server 출처가 아니다",
                    "type": "value_error",
                }
            ]
        )
    job = payload.to_job(target)
    logger.info(
        "분석을 접수했습니다: analysis_id=%s note_id=%s segments=%d candidates=%d snapshot_key=%s",
        job.analysis_id,
        job.note_id,
        len(job.transcript.segments),
        len(job.ledger.candidates) if job.ledger else 0,
        job.ledger.snapshot_key if job.ledger else None,
    )
    # **버린 원장도 반드시 남깁니다.** 조용히 버리면 요약이 왜 원장을 안 봤는지 못 밝힙니다.
    # 사유는 종류가 적은 값입니다 — 지표 축으로 그대로 씁니다. 어느 후보가 걸렸는지는
    # 안 적습니다. 본문이 전사이고 개인정보입니다.
    if (rejection := payload.ledger_outcome()[1]) is not None:
        logger.warning(
            "원장을 쓰지 않고 전사만으로 분석합니다: analysis_id=%s reason=%s candidates=%d",
            job.analysis_id,
            rejection.value,
            len(payload.candidate_ledger.candidates) if payload.candidate_ledger else 0,
        )
    # **버린 행은 반드시 남깁니다.** 조용히 버리면 요약이 왜 짧은지 나중에 못 밝힙니다.
    # 사유별 개수만 남기고 본문은 안 남깁니다. 전사는 개인정보입니다.
    if discarded := payload.discarded():
        logger.warning(
            "쓸 수 없는 전사 행을 버렸습니다: analysis_id=%s discarded=%d %s",
            job.analysis_id,
            sum(discarded.values()),
            {reason.value: count for reason, count in discarded.items()},
        )
    # 응답을 보낸 뒤에 돕니다. 여기서 기다리면 202가 분석이 끝날 때까지 안 나갑니다.
    background.add_task(analyze, job)
    return AnalysisAcceptedResponse(analysis_id=job.analysis_id)
