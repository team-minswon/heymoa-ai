from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictStr

from heymoa.application.dto.assignee import PersonAssigneeDto, SpeakerLabelAssigneeDto
from heymoa.application.dto.meeting_analysis.input import ParticipantKind, ProposalReferenceDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

type KnowledgeTsid = Annotated[
    str, Field(strict=True, pattern=CANONICAL_TSID), AfterValidator(validate_tsid_wire)
]


class KnowledgeReferenceBody(ServerBody):
    type: Literal["APPROVED"]
    item_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]

    def to_value(self) -> ApprovedReferenceDto:
        return ApprovedReferenceDto(parse_tsid(self.item_id), self.revision)


class _ProjectOriginalProposalBody(ServerBody):
    proposal_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]

    def to_value(self) -> ProposalReferenceDto:
        return ProposalReferenceDto(parse_tsid(self.proposal_id), self.revision)


class _ApprovedEvidenceBody(ServerBody):
    id: KnowledgeTsid
    note_id: KnowledgeTsid
    segment_id: KnowledgeTsid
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


class _PersonAssigneeBody(ServerBody):
    type: Literal["USER", "GUEST"]
    id: KnowledgeTsid
    name: StrictStr

    def to_value(self) -> PersonAssigneeDto:
        return PersonAssigneeDto(ParticipantKind(self.type), parse_tsid(self.id), self.name)


class _SpeakerLabelAssigneeBody(ServerBody):
    type: Literal["SPEAKER_LABEL"]
    note_id: KnowledgeTsid
    label: StrictStr

    def to_value(self) -> SpeakerLabelAssigneeDto:
        return SpeakerLabelAssigneeDto(parse_tsid(self.note_id), self.label)


type _KnowledgeAssigneeBody = Annotated[
    _PersonAssigneeBody | _SpeakerLabelAssigneeBody, Field(discriminator="type")
]
"""서버 계약은 `type` 만 필수인 한 객체이지만 종류마다 쓰는 필드가 정해져 있어 종류로 가릅니다."""


class ApprovedItemBody(ServerBody):
    reference: KnowledgeReferenceBody
    kind: ProposalKind
    content: StrictStr
    current: StrictBool
    task_status: TaskStatus | None
    assignee: _KnowledgeAssigneeBody | None = None
    due: date | None = None
    evidence: list[KnowledgeTsid]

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


class ApprovedRelationBody(ServerBody):
    current: StrictBool
    id: KnowledgeTsid
    source: KnowledgeReferenceBody
    target: KnowledgeReferenceBody
    kind: StrictStr
    label: StrictStr
    definition_version: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]
    reason: StrictStr | None
    conditions: StrictStr | None
    evidence: list[KnowledgeTsid]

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


class KnowledgePageBody[T](ServerBody):
    items: list[T]
    has_more: StrictBool
    next_after_id: KnowledgeTsid | None


class KnowledgeItemsBody(KnowledgePageBody[ApprovedItemBody]):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]


class KnowledgeItemBody(ServerBody):
    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    item: ApprovedItemBody
    relations: KnowledgePageBody[ApprovedRelationBody] | None
    evidence: KnowledgePageBody[_ApprovedEvidenceBody] | None


class KnowledgeChangesBody(ServerBody):
    """`since` 뒤로 바뀐 항목입니다. 필드 이름은 APP-921 서버 계약이 확정되면 맞춥니다."""

    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    items: list[ApprovedItemBody]
    ended_item_ids: list[KnowledgeTsid]
    has_more: StrictBool
    next_cursor: StrictStr | None


class KnowledgeResponseBody(ServerBody):
    success: StrictBool
    data: dict[str, object] | None
    error: dict[str, object] | None
