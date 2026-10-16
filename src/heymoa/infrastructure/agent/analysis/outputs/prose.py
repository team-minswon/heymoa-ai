"""요약 두 호출의 구조화 출력입니다. 본문 거르기와 모델 번호 변환을 같은 경계에서 수행합니다."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, create_model

from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
)
from heymoa.infrastructure.agent.analysis.outputs.summary_text import clean_summary_text

__all__ = ["MeetingOverviewOutput", "prose_output"]


class AgendaProseOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: StrictStr
    agenda_summary: StrictStr
    proposals: list[StrictStr] = Field(min_length=1)

    def to_draft(self) -> AgendaProseDraftDto:
        return AgendaProseDraftDto(
            _clean_required_text(self.title),
            _clean_required_text(self.agenda_summary),
            tuple(dict.fromkeys(int(label[1:]) for label in self.proposals)),
        )


class MeetingOverviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: StrictStr
    summary: StrictStr

    def to_draft(self) -> MeetingOverviewDraftDto:
        return MeetingOverviewDraftDto(
            _clean_required_text(self.headline), _clean_required_text(self.summary)
        )


def prose_output(count: int) -> type[AgendaProseOutput]:
    if count < 1:
        raise ValueError("안건 해석에는 명제가 하나 이상 필요합니다")
    labels = Literal.__getitem__(tuple(f"P{number}" for number in range(1, count + 1)))
    return create_model(
        "AgendaProseOutput",
        __base__=AgendaProseOutput,
        proposals=(list.__class_getitem__(labels), Field(min_length=1)),
    )


def _clean_required_text(text: str) -> str:
    shown = clean_summary_text(text)
    if not shown:
        raise ValueError("요약 출력을 거른 뒤 내용이 남지 않았습니다")
    return shown
