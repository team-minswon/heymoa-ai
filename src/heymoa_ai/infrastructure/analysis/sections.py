"""분석 항목 하나 = 지시문 + 출력 스키마 + 도메인 변환.

`SECTIONS`에 `Section`을 더하면 그래프가 노드를 만든다.
형식 규칙은 스키마가 갖는다 — 지시문에 적으면 규칙이 두 곳으로 갈린다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from heymoa_ai.domain.entities.analysis import ActionItem, Insight

__all__ = ["SECTIONS", "ActionItemsOut", "InsightsOut", "Section"]


class ActionItemOut(BaseModel):
    content: str = Field(description="해야 할 일 하나. 한 문장으로.")
    assignee: str | None = Field(
        default=None, description="전사에서 담당자가 분명할 때만. 추측하지 않는다."
    )


class ActionItemsOut(BaseModel):
    items: list[ActionItemOut] = Field(default_factory=list)

    def to_domain(self) -> tuple[ActionItem, ...]:
        return tuple(ActionItem(content=i.content, assignee=i.assignee) for i in self.items)


class InsightOut(BaseModel):
    content: str = Field(description="드러난 문제·리스크·결정의 근거 하나.")


class InsightsOut(BaseModel):
    items: list[InsightOut] = Field(default_factory=list)

    def to_domain(self) -> tuple[Insight, ...]:
        return tuple(Insight(content=i.content) for i in self.items)


@dataclass(frozen=True, slots=True)
class Section:
    """`schema`가 없으면 모델이 뱉은 텍스트를 그대로 쓴다."""

    key: str
    instruction: str
    schema: type[BaseModel] | None = None
    to_domain: Callable[[Any], Any] = str


OVERVIEW = Section(
    key="overview",
    instruction=(
        "위 회의에서 무엇을 다뤘고 무엇이 정해졌는지 3~5문장으로 요약하라.\n"
        "제목을 붙이지 말고 본문만 쓴다. 전사에 없는 내용을 지어내지 않는다."
    ),
)

ACTION_ITEMS = Section(
    key="action_items",
    instruction=(
        "위 회의에서 나온 실행 항목을 뽑아라.\n"
        "실제로 누군가 해야 하는 일만 담는다. 논의만 하고 끝난 것은 제외한다.\n"
        "할 일이 없으면 빈 목록을 반환하라 — 없는 일을 만들지 않는다."
    ),
    schema=ActionItemsOut,
    to_domain=lambda out: out.to_domain(),
)

INSIGHTS = Section(
    key="insights",
    instruction=(
        "위 회의에서 나중에 다시 볼 가치가 있는 것을 뽑아라.\n"
        "드러난 문제, 리스크, 결정을 내린 근거 같은 것이다.\n"
        "실행 항목과 겹치는 내용은 넣지 않는다. 없으면 빈 목록을 반환하라."
    ),
    schema=InsightsOut,
    to_domain=lambda out: out.to_domain(),
)

SECTIONS = (OVERVIEW, ACTION_ITEMS, INSIGHTS)
