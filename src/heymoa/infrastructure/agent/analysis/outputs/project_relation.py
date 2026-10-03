"""이번 회의 명제 → 프로젝트 항목 관계와 기존 할 일 변경의 구조화 출력입니다.

출발은 이번 회의 명제 라벨(`D1`), 도착은 `project_items` 의 번호로 받습니다. 끝낼 표시와 할 일 상태는
출력에 없습니다 — 코드가 관계 종류 정의에서 붙입니다. 해석과 선별은 application 의
`screen_project_relations` 가 합니다. enum 필드의 설명은 `$ref` 옆에 둘 수 없어 클래스 docstring 에 둡니다. 출력 한 벌의 중첩 모델이라 한
파일에 둡니다.
"""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from heymoa.application.dto.meeting_analysis.project_relation import (
    FieldChangeDto,
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    TaskChangeDraftDto,
)
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssigneeOutput
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import ProposalLabel

__all__ = ["ProjectRelationOutput"]

STRICT = ConfigDict(extra="forbid")

_SOURCE = "이번 회의 명제 라벨입니다. 예: D1(결정)·T2(할 일)"


class ProjectLinkOutput(BaseModel):
    """이번 회의 명제에서 프로젝트 항목으로 가는 관계 하나입니다. kind 는 relation_kinds 에 적힌
    종류와 방향을 따르고, judgment 는 발화 근거가 분명하면 PROPOSED, 애매하면 UNCERTAIN 입니다."""

    model_config = STRICT
    source: ProposalLabel = Field(description=_SOURCE)
    target: StrictInt = Field(description="project_items 의 number")
    kind: ProjectRelationKind
    judgment: RelationJudgment
    reason: StrictStr
    conditions: StrictStr | None = Field(description="관계가 성립하는 조건. 없으면 null")
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self) -> ProjectRelationDraftDto:
        return ProjectRelationDraftDto(
            self.kind,
            self.source,
            self.target,
            self.judgment,
            self.reason,
            self.conditions,
            tuple(self.citations),
        )


class AssigneeChangeOutput(BaseModel):
    """담당을 바꿀 때만 적습니다. value 가 null 이면 담당을 비웁니다."""

    model_config = STRICT
    value: AssigneeOutput | None


class DueChangeOutput(BaseModel):
    """기한을 바꿀 때만 적습니다. value 는 YYYY-MM-DD 날짜이고, null 이면 기한을 비웁니다."""

    model_config = STRICT
    value: StrictStr | None


class TaskChangeOutput(BaseModel):
    """기존 할 일 하나의 담당·기한 변경입니다. 바꾸지 않는 칸은 null 입니다. 완료·취소는 relations 로 냅니다."""

    model_config = STRICT
    source: ProposalLabel = Field(description=_SOURCE)
    target: StrictInt = Field(description="바꿀 할 일의 project_items number")
    assignee: AssigneeChangeOutput | None
    due: DueChangeOutput | None
    reason: StrictStr
    citations: list[StrictInt] = Field(description="판단에 쓴 utterances 번호")

    def to_draft(self) -> TaskChangeDraftDto:
        assignee = self.assignee
        return TaskChangeDraftDto(
            self.source,
            self.target,
            None
            if assignee is None
            else FieldChangeDto(None if assignee.value is None else assignee.value.to_draft()),
            None if self.due is None else FieldChangeDto(self.due.value),
            self.reason,
            tuple(self.citations),
        )


class ProjectRelationOutput(ItemListOutput):
    """이번 회의 명제와 프로젝트 항목의 관계, 기존 할 일의 변경 제안입니다."""

    model_config = STRICT
    relations: list[ProjectLinkOutput]
    task_changes: list[TaskChangeOutput]

    def to_drafts(self) -> ProjectRelationDraftsDto:
        return ProjectRelationDraftsDto(
            tuple(item.to_draft() for item in self.relations),
            tuple(item.to_draft() for item in self.task_changes),
            len(self.rejected_fields()),
        )
