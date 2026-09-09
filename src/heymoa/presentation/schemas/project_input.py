from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictStr

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
    ProjectInput,
    ProjectSnapshot,
    TaskStatus,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.meeting_input import MeetingInputBody

__all__ = ["ProjectInputBody", "ProjectTsid"]

type ProjectTsid = Annotated[
    str, Field(strict=True, pattern=CANONICAL_TSID), AfterValidator(validate_tsid_wire)
]
type _Positive = Annotated[int, Field(strict=True, gt=0)]
type _NonNegative = Annotated[int, Field(strict=True, ge=0)]


class _ApprovedReferenceBody(Wire):
    type: Literal["APPROVED"]
    item_id: ProjectTsid
    revision: _Positive

    def to_value(self) -> ApprovedReference:
        return ApprovedReference(parse_tsid(self.item_id), self.revision)


class _ProjectOriginalProposalBody(Wire):
    proposal_id: ProjectTsid
    revision: _Positive

    def to_value(self) -> ProposalReference:
        return ProposalReference(parse_tsid(self.proposal_id), self.revision)


class _ApprovedEvidenceBody(Wire):
    id: ProjectTsid
    note_id: ProjectTsid
    segment_id: ProjectTsid
    text: StrictStr
    original_proposal_ref: _ProjectOriginalProposalBody | None

    def to_value(self) -> ApprovedEvidence:
        return ApprovedEvidence(
            parse_tsid(self.id),
            parse_tsid(self.note_id),
            parse_tsid(self.segment_id),
            self.text,
            self.original_proposal_ref.to_value()
            if self.original_proposal_ref is not None
            else None,
        )


class _ApprovedItemBody(Wire):
    reference: _ApprovedReferenceBody
    kind: ProposalKind
    content: StrictStr
    current: StrictBool
    task_status: TaskStatus | None
    assignee_text: StrictStr | None
    due_text: StrictStr | None
    evidence: list[ProjectTsid]

    def to_value(self) -> ApprovedItem:
        return ApprovedItem(
            self.reference.to_value(),
            self.kind,
            self.content,
            self.current,
            self.task_status,
            self.assignee_text,
            self.due_text,
            tuple(parse_tsid(item) for item in self.evidence),
        )


class _ApprovedRelationBody(Wire):
    id: ProjectTsid
    source: _ApprovedReferenceBody
    target: _ApprovedReferenceBody
    kind: StrictStr
    label: StrictStr
    definition_version: _Positive
    reason: StrictStr
    conditions: StrictStr | None
    evidence: list[ProjectTsid]

    def to_value(self) -> ApprovedRelation:
        return ApprovedRelation(
            parse_tsid(self.id),
            self.source.to_value(),
            self.target.to_value(),
            self.kind,
            self.label,
            self.definition_version,
            self.reason,
            tuple(parse_tsid(item) for item in self.evidence),
            self.conditions,
        )


class _ProjectSnapshotBody(Wire):
    project_id: ProjectTsid
    description: StrictStr | None
    description_revision: _NonNegative
    approval_version: _NonNegative
    complete: StrictBool
    consistent: StrictBool
    items: list[_ApprovedItemBody]
    relations: list[_ApprovedRelationBody]
    evidence: list[_ApprovedEvidenceBody]

    def to_value(self) -> ProjectSnapshot:
        return ProjectSnapshot(
            parse_tsid(self.project_id),
            self.description,
            self.description_revision,
            self.approval_version,
            self.complete,
            self.consistent,
            tuple(item.to_value() for item in self.items),
            tuple(item.to_value() for item in self.relations),
            tuple(item.to_value() for item in self.evidence),
        )


class ProjectInputBody(Wire):
    project: _ProjectSnapshotBody
    meeting: MeetingInputBody | None
    related: list[_ProjectSnapshotBody] = Field(default_factory=list)
    """프로젝트 간 연결에서 함께 읽는 다른 프로젝트들입니다. 각각 자기 승인 버전을 갖습니다."""

    def to_input(self) -> ProjectInput:
        return ProjectInput(
            self.project.to_value(),
            self.meeting.to_input() if self.meeting is not None else None,
            tuple(snapshot.to_value() for snapshot in self.related),
        )
