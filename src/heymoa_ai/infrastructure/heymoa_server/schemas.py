"""우리가 heymoa-server로 보내는 wire 포맷.

`presentation/schemas/`가 아니라 여기 있는 이유 — 이걸 쓰는 건 infrastructure고,
infrastructure는 presentation을 import할 수 없다(레이어 방향).
"""

from typing import Literal

from pydantic import BaseModel

from heymoa_ai.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisError", "FailedCallback", "SucceededCallback"]


class SucceededCallback(BaseModel):
    """셋 다 markdown 문자열이다. 없으면 빈 문자열이지 빈 배열이 아니다."""

    analysisId: str  # noqa: N815 — 계약이 camelCase다
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str
    actionItems: str  # noqa: N815
    insights: str

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysisId=analysis_id,
            overview=result.overview,
            actionItems=result.action_items,
            insights=result.insights,
        )


class AnalysisError(BaseModel):
    code: str
    message: str


class FailedCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisError
