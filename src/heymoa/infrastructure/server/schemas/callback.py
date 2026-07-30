"""분석 callback 계약의 wire 모델. 노트 조회와 다른 이유로 바뀐다."""

from typing import Literal

from pydantic import BaseModel

from heymoa.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisErrorBody", "FailedCallback", "SucceededCallback"]


class SucceededCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str
    actionItems: str  # noqa: N815
    insights: str

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysisId=analysis_id,
            overview=result.sections.get("overview", ""),
            actionItems=result.sections.get("action_items", ""),
            insights=result.sections.get("insights", ""),
        )


class AnalysisErrorBody(BaseModel):
    code: str
    message: str


class FailedCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisErrorBody
