"""할 일 담당·기한의 구조화 출력입니다.

할 일은 할 일 표의 번호(`T#` 의 숫자)로, 담당은 `speakers`·`participants` 표의 번호로 받습니다. 그래서
할 일이 아닌 명제의 담당·기한과 이름 원문이 출력에 존재하지 않습니다. 기한은 날짜 문자열 그대로 받고
해석은 application 의 `screen_assignments` 가 합니다. 출력 한 벌의 중첩 모델이라 한 파일에 둡니다.
"""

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
    """할 일 하나의 담당·기한입니다. 정할 수 없으면 값을 null 로 두고 후보만 적습니다."""

    model_config = STRICT
    action_item: StrictInt = Field(description="할 일 T# 의 번호")
    assignee: AssigneeOutput | None
    assignee_candidates: list[AssigneeOutput]
    due: StrictStr | None = Field(
        description="YYYY-MM-DD 날짜. 상대 표현은 analysis_date 를 오늘로 보고 계산합니다"
    )
    due_candidates: list[StrictStr] = Field(description="YYYY-MM-DD 날짜 후보")
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self) -> AssignmentDraftDto:
        return AssignmentDraftDto(
            self.action_item,
            self.assignee.to_draft() if self.assignee is not None else None,
            tuple(item.to_draft() for item in self.assignee_candidates),
            self.due,
            tuple(self.due_candidates),
            tuple(self.citations),
        )


class AssignmentOutput(ItemListOutput):
    """할 일마다 담당·기한 하나입니다."""

    model_config = STRICT
    assignments: list[ActionAssignmentOutput]

    def to_drafts(self) -> AssignmentDraftsDto:
        return AssignmentDraftsDto(
            tuple(item.to_draft() for item in self.assignments), len(self.rejected_fields())
        )
