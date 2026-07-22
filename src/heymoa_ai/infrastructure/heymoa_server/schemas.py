"""우리가 heymoa-server로 보내는 wire 포맷.

infrastructure는 presentation을 import할 수 없어서 여기 있다.
"""

from typing import Literal

from pydantic import BaseModel

from heymoa_ai.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisError", "FailedCallback", "SucceededCallback"]


class SucceededCallback(BaseModel):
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
