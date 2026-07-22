"""우리가 heymoa-server로 보내는 wire 포맷.

infrastructure는 presentation을 import할 수 없어서 여기 있다.
구조를 markdown으로 바꾸는 것도 여기서 한다.
"""

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from heymoa_ai.domain.entities.analysis import ActionItem, AnalysisResult, Insight

__all__ = ["AnalysisError", "FailedCallback", "SucceededCallback"]


def _render_action_items(items: Iterable[ActionItem]) -> str:
    return "\n".join(
        f"- {item.assignee}: {item.content}" if item.assignee else f"- {item.content}"
        for item in items
    )


def _render_insights(items: Iterable[Insight]) -> str:
    return "\n".join(f"- {item.content}" for item in items)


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
            actionItems=_render_action_items(result.action_items),
            insights=_render_insights(result.insights),
        )


class AnalysisError(BaseModel):
    code: str
    message: str


class FailedCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisError
