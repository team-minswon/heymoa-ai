from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictStr, model_validator

from heymoa.application.dto.assignee import PersonAssigneeDto, SpeakerLabelAssigneeDto
from heymoa.application.dto.meeting_analysis.input import ParticipantKind, ProposalReferenceDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
    ProjectInputDto,
    ProjectSnapshotDto,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.presentation.schemas.base import Wire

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

    def to_value(self) -> ApprovedReferenceDto:
        return ApprovedReferenceDto(parse_tsid(self.item_id), self.revision)


class _ProjectOriginalProposalBody(Wire):
    proposal_id: ProjectTsid
    revision: _Positive

    def to_value(self) -> ProposalReferenceDto:
        return ProposalReferenceDto(parse_tsid(self.proposal_id), self.revision)


class _ApprovedEvidenceBody(Wire):
    id: ProjectTsid
    note_id: ProjectTsid
    segment_id: ProjectTsid
    text: StrictStr
    original_proposal_ref: _ProjectOriginalProposalBody | None

    def to_value(self) -> ApprovedEvidenceDto:
        return ApprovedEvidenceDto(
            parse_tsid(self.id),
            parse_tsid(self.note_id),
            parse_tsid(self.segment_id),
            self.text,
            self.original_proposal_ref.to_value()
            if self.original_proposal_ref is not None
            else None,
        )


class _PersonAssigneeBody(Wire):
    type: Literal["USER", "GUEST"]
    id: ProjectTsid
    name: Annotated[StrictStr, Field(min_length=1)]

    def to_value(self) -> PersonAssigneeDto:
        return PersonAssigneeDto(ParticipantKind(self.type), parse_tsid(self.id), self.name)


class _SpeakerLabelAssigneeBody(Wire):
    type: Literal["SPEAKER_LABEL"]
    note_id: ProjectTsid
    label: Annotated[StrictStr, Field(min_length=1)]

    def to_value(self) -> SpeakerLabelAssigneeDto:
        return SpeakerLabelAssigneeDto(parse_tsid(self.note_id), self.label)


type _ProjectAssigneeBody = Annotated[
    _PersonAssigneeBody | _SpeakerLabelAssigneeBody, Field(discriminator="type")
]


class _ApprovedItemBody(Wire):
    reference: _ApprovedReferenceBody
    kind: ProposalKind
    content: StrictStr
    current: StrictBool
    task_status: TaskStatus | None
    assignee: _ProjectAssigneeBody | None = None
    """서버는 null 일 때 키를 뺄 수 있어 빠진 키를 null 과 같게 읽습니다."""
    due: date | None = None
    evidence: list[ProjectTsid]

    def to_value(self) -> ApprovedItemDto:
        return ApprovedItemDto(
            self.reference.to_value(),
            self.kind,
            self.content,
            self.current,
            self.task_status,
            None if self.assignee is None else self.assignee.to_value(),
            self.due,
            tuple(parse_tsid(item) for item in self.evidence),
        )


class _ApprovedRelationBody(Wire):
    id: ProjectTsid
    source: _ApprovedReferenceBody
    target: _ApprovedReferenceBody
    kind: StrictStr
    label: StrictStr
    definition_version: _Positive
    reason: StrictStr | None
    conditions: StrictStr | None
    evidence: list[ProjectTsid]

    def to_value(self) -> ApprovedRelationDto:
        return ApprovedRelationDto(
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
    items: list[_ApprovedItemBody]
    relations: list[_ApprovedRelationBody]
    evidence: list[_ApprovedEvidenceBody]

    @model_validator(mode="before")
    @classmethod
    def _drop_retired(cls, value: object) -> object:
        """옛 server 가 보내던 `complete` · `consistent` 를 떼고 읽습니다. 늘 참이라 읽지 않습니다(APP-922).
        server 가 이 칸을 보내지 않게 되면 이 검증기를 지웁니다."""
        if not isinstance(value, dict):
            return value
        return {k: v for k, v in value.items() if k not in ("complete", "consistent")}

    def to_value(self) -> ProjectSnapshotDto:
        return ProjectSnapshotDto(
            parse_tsid(self.project_id),
            self.description,
            self.description_revision,
            self.approval_version,
            tuple(item.to_value() for item in self.items),
            tuple(item.to_value() for item in self.relations),
            tuple(item.to_value() for item in self.evidence),
        )


class ProjectInputBody(Wire):
    project: _ProjectSnapshotBody

    def to_input(self) -> ProjectInputDto:
        return ProjectInputDto(self.project.to_value())
