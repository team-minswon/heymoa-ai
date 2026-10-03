"""회의 평가의 구조화 출력입니다.

명제는 입력에 보인 라벨(`D1`)을 그대로 받습니다. 라벨이면 종류 글자가 남아 선별의 종류 검사가 잡습니다.
enum 필드에 `Field(description=…)` 을 달지 않습니다 — `$ref` 옆 키워드는 게이트웨이의 strict
JSON schema 가 거절합니다. 설명은 클래스 docstring(object description)에 둡니다.
"""

import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt, StrictStr

from heymoa.application.dto.meeting_analysis.result import (
    EvaluationAxis,
    EvaluationDraftsDto,
    ObservationDraftDto,
)
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput

__all__ = ["EvaluationOutput", "ProposalLabel"]

# 구조화 출력의 모든 object는 추가 필드를 거절하고 모든 필드를 요구합니다.
STRICT = ConfigDict(extra="forbid")

_LEADING_LABEL = re.compile(r"\s*\[?([A-Za-z]\d+)\b")


def _leading_label(text: str) -> str:
    """모델이 라벨 뒤에 종류 이름이나 설명을 붙여 써도(`D1(결정): …`) 앞의 라벨만 넘깁니다."""
    found = _LEADING_LABEL.match(text)
    return found.group(1) if found else text


ProposalLabel = Annotated[StrictStr, AfterValidator(_leading_label)]
"""모델이 낸 명제 라벨입니다. 라벨로 시작하지 않는 글은 그대로 넘겨 선별이 거절하게 합니다."""

_LABEL = "종류 글자가 붙은 명제 라벨입니다. 예: D1(결정)·T2(할 일)·I1(이슈)·Q1(질문)·S1(현황)·N1(인사이트)"


class ObservationOutput(BaseModel):
    model_config = STRICT
    axis: EvaluationAxis
    observation: str
    suggestion: str
    proposals: list[ProposalLabel] = Field(description=_LABEL)
    citations: list[StrictInt]


class EvaluationOutput(ItemListOutput):
    model_config = STRICT
    observations: list[ObservationOutput]
    scope: str
    criteria: str
    unavailable_reason: str | None

    def to_drafts(self) -> EvaluationDraftsDto:
        """라벨·번호 그대로 옮깁니다. 해석과 선별은 application 의 `screen_evaluation` 몫입니다."""
        return EvaluationDraftsDto(
            tuple(
                ObservationDraftDto(
                    item.axis,
                    item.observation,
                    item.suggestion,
                    tuple(item.proposals),
                    tuple(item.citations),
                )
                for item in self.observations
            ),
            self.scope,
            self.criteria,
            self.unavailable_reason,
            len(self.rejected_fields()),
        )
