from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from heymoa.application.dto.project_analysis.comparison import (
    ApprovedUpdate,
    ContentChange,
    NewApproval,
    ProjectComparison,
    ProjectRelation,
    ReviewSupport,
    TextChange,
    UnresolvedReview,
)
from heymoa.application.dto.project_analysis.input import ProjectInput, TaskStatus
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import resolve_citations
from heymoa.application.services.project_references import (
    resolve_approved,
    resolve_project_evidence,
    resolve_review,
)
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.rendering.relations import describe_relations

__all__ = ["ComparisonOutput"]


class ProjectOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemNumber(ProjectOutput):
    number: StrictInt
    revision: StrictInt


class SupportOutput(ProjectOutput):
    item: ItemNumber = Field(description="이번 효과를 뒷받침하는 REVIEW 번호·revision입니다.")
    citations: list[StrictInt] = Field(description="근거 meeting.utterances 번호입니다.")

    def to_support(self, inputs: ProjectInput) -> ReviewSupport:
        return ReviewSupport(
            resolve_review(inputs, self.item.number, self.item.revision),
            _citations(inputs, self.citations),
        )


class ContentOutput(ProjectOutput):
    value: str = Field(description="승인할 최종 내용이며 빈 내용은 허용하지 않습니다.")


class TextOutput(ProjectOutput):
    value: str | None = Field(description="원문 문자열은 값 지정, null은 명시적 해제입니다.")


class UpdateOutput(ProjectOutput):
    target: ItemNumber = Field(description="변경할 APPROVED 번호·기대 revision입니다.")
    support: list[SupportOutput]
    content: ContentOutput | None = Field(description="null은 내용 미변경입니다.")
    current: StrictBool | None = Field(
        description="대체는 false, 공존은 유지, null은 미변경입니다."
    )
    task_status: TaskStatus | None = Field(
        description="업무의 완료·취소 상태입니다. 원장 CLOSED와 별개이며 null은 미변경입니다."
    )
    assignee: TextOutput | None = Field(
        description="실제 발화·제공된 화자 이름의 담당 표현입니다. null은 미변경입니다."
    )
    due: TextOutput | None = Field(description="근거 발화의 기한 원문입니다. null은 미변경입니다.")

    def to_update(self, inputs: ProjectInput) -> ApprovedUpdate:
        return ApprovedUpdate(
            resolve_approved(inputs.project, self.target.number, self.target.revision),
            tuple(item.to_support(inputs) for item in self.support),
            ContentChange(self.content.value) if self.content else None,
            self.current,
            self.task_status,
            _text(self.assignee),
            _text(self.due),
        )


class AdditionOutput(ProjectOutput):
    source: SupportOutput
    assignee: TextOutput | None
    due: TextOutput | None

    def to_addition(self, inputs: ProjectInput) -> NewApproval:
        return NewApproval(self.source.to_support(inputs), _text(self.assignee), _text(self.due))


class ProjectLinkOutput(ProjectOutput):
    source: ItemNumber
    target: ItemNumber
    kind: ProjectRelationKind = Field(description=describe_relations(ProjectRelationKind))
    judgment: RelationJudgment = Field(
        description="근거로 확인되면 PROPOSED, 추가 확인이 필요하면 UNCERTAIN입니다."
    )
    reason: str
    conditions: str | None
    citations: list[StrictInt] = Field(
        description="관계를 뒷받침하는 meeting.utterances 번호입니다."
    )
    approved_evidence: list[StrictInt] = Field(
        description="대상 승인항목에 속한 project.evidence 번호입니다."
    )

    def to_relation(self, inputs: ProjectInput) -> ProjectRelation:
        return ProjectRelation(
            resolve_review(inputs, self.source.number, self.source.revision),
            resolve_approved(inputs.project, self.target.number, self.target.revision),
            self.kind,
            self.judgment,
            self.reason,
            self.conditions,
            _citations(inputs, self.citations),
            resolve_project_evidence(inputs.project, tuple(self.approved_evidence)),
        )


class UnresolvedOutput(ProjectOutput):
    item: ItemNumber
    reason: str


class ComparisonOutput(ProjectOutput):
    relations: list[ProjectLinkOutput]
    updates: list[UpdateOutput] = Field(
        description="확인된 변경 제안입니다. 재언급은 근거 추가만, 보강은 내용·담당·기한의 실제 변경을 담습니다."
    )
    additions: list[AdditionOutput] = Field(
        description="신규 승인 후보입니다. 대체는 이전 유효성 해제와 함께, 재언급·보강과는 별도로 제안합니다."
    )
    limitations: list[str]
    unresolved: list[UnresolvedOutput]

    def to_result(self, inputs: ProjectInput) -> ProjectComparison:
        return ProjectComparison(
            tuple(item.to_relation(inputs) for item in self.relations),
            tuple(item.to_update(inputs) for item in self.updates),
            tuple(item.to_addition(inputs) for item in self.additions),
            tuple(self.limitations),
            tuple(
                UnresolvedReview(
                    resolve_review(inputs, item.item.number, item.item.revision), item.reason
                )
                for item in self.unresolved
            ),
        )


def _text(value: TextOutput | None) -> TextChange | None:
    return TextChange(value.value) if value else None


def _citations(inputs: ProjectInput, numbers: list[int]) -> tuple[Tsid, ...]:
    if inputs.meeting is None:
        raise ValueError("검토 전사 근거를 복원할 회의가 없습니다")
    return resolve_citations(inputs.meeting, tuple(numbers))
