"""우리가 heymoa-server로 보내는 wire 포맷.

`presentation/schemas/`가 아니라 여기 있는 이유 — 이걸 쓰는 건 infrastructure고,
infrastructure는 presentation을 import할 수 없다(레이어 방향).

구조를 markdown으로 바꾸는 것도 여기서 한다. server는 이 값을 파싱하지 않고
그대로 저장하며, web이 markdown으로 렌더한다.
"""

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from heymoa_ai.domain.entities.analysis import ActionItem, AnalysisResult, Insight

__all__ = ["AnalysisError", "FailedCallback", "SucceededCallback"]


def _render_action_items(items: Iterable[ActionItem]) -> str:
    """담당자가 있으면 앞에 붙인다. 항목이 없으면 빈 문자열 — 계약이 정한 값이다."""
    return "\n".join(
        f"- {item.assignee}: {item.content}" if item.assignee else f"- {item.content}"
        for item in items
    )


def _render_insights(items: Iterable[Insight]) -> str:
    return "\n".join(f"- {item.content}" for item in items)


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
