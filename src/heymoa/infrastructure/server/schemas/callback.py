"""분석 callback 계약의 wire 모델. 노트 조회와 다른 이유로 바뀐다."""

from typing import Literal

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = ["AnalysisErrorBody", "FailedCallback", "SucceededCallback"]


class SucceededCallback(ServerBody):
    analysis_id: str
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str
    action_items: str
    insights: str

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysis_id=analysis_id,
            overview=result.sections.get("overview", ""),
            action_items=result.sections.get("action_items", ""),
            insights=result.sections.get("insights", ""),
        )


class AnalysisErrorBody(ServerBody):
    code: str
    message: str


class FailedCallback(ServerBody):
    analysis_id: str
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisErrorBody
