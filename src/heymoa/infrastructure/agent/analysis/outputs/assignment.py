"""할 일 담당·기한의 구조화 출력입니다."""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from heymoa.application.dto.meeting_analysis.assignment import (
    AssigneeDraftDto,
    AssignmentDraftDto,
    AssignmentDraftsDto,
)
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput

__all__ = ["AssigneeOutput", "AssignmentOutput"]

STRICT = ConfigDict(extra="forbid")


class AssigneeOutput(BaseModel):
    """담당 한 사람입니다. 회의에서 말한 사람이면 speaker 에 speakers 번호를, 말하지 않은 참여자만
    participant 에 participants 번호를 적고 다른 칸은 null 입니다."""

    model_config = STRICT
    speaker: StrictInt | None
    participant: StrictInt | None

    def to_draft(self) -> AssigneeDraftDto:
        return AssigneeDraftDto(self.speaker, self.participant)


class ActionAssignmentOutput(BaseModel):
    """할 일 하나의 담당·기한입니다. 정할 수 없는 값은 null 로 둡니다."""

    model_config = STRICT
    action_item: StrictInt = Field(description="할 일 T# 의 번호")
    assignee: AssigneeOutput | None
    due: StrictStr | None = Field(
        description="YYYY-MM-DD 날짜. 상대 표현은 analysis_date 를 오늘로 보고 계산합니다"
    )
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self) -> AssignmentDraftDto:
        return AssignmentDraftDto(
            self.action_item,
            self.assignee.to_draft() if self.assignee is not None else None,
            self.due,
            tuple(self.citations),
        )


class AssignmentOutput(ItemListOutput):
    """할 일마다 담당과 기한 하나입니다."""

    model_config = STRICT
    assignments: list[ActionAssignmentOutput]

    def to_drafts(self) -> AssignmentDraftsDto:
        return AssignmentDraftsDto(
            tuple(item.to_draft() for item in self.assignments), len(self.rejected_fields())
        )
