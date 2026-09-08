from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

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

__all__ = ["ComparisonOutput"]


class ProjectOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemNumber(ProjectOutput):
    number: StrictInt
    revision: StrictInt


class SupportOutput(ProjectOutput):
    item: ItemNumber
    citations: list[StrictInt]

    def to_support(self, inputs: ProjectInput) -> ReviewSupport:
        return ReviewSupport(
            resolve_review(inputs, self.item.number, self.item.revision),
            _citations(inputs, self.citations),
        )


class ContentOutput(ProjectOutput):
    value: str


class TextOutput(ProjectOutput):
    value: str | None


class UpdateOutput(ProjectOutput):
    target: ItemNumber
    support: list[SupportOutput]
    content: ContentOutput | None
    current: StrictBool | None
    task_status: TaskStatus | None
    assignee: TextOutput | None
    due: TextOutput | None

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
    kind: ProjectRelationKind
    judgment: RelationJudgment
    reason: str
    conditions: str | None
    citations: list[StrictInt]
    approved_evidence: list[StrictInt]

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
    updates: list[UpdateOutput]
    additions: list[AdditionOutput]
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
