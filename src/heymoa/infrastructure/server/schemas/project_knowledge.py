from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictStr

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
    TaskStatus,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

type KnowledgeTsid = Annotated[
    str, Field(strict=True, pattern=CANONICAL_TSID), AfterValidator(validate_tsid_wire)
]


class KnowledgeReferenceBody(ServerBody):
    type: Literal["APPROVED"]
    item_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]

    def to_value(self) -> ApprovedReference:
        return ApprovedReference(parse_tsid(self.item_id), self.revision)


class _ProjectOriginalProposalBody(ServerBody):
    proposal_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]

    def to_value(self) -> ProposalReference:
        return ProposalReference(parse_tsid(self.proposal_id), self.revision)


class _ApprovedEvidenceBody(ServerBody):
    id: KnowledgeTsid
    note_id: KnowledgeTsid
    segment_id: KnowledgeTsid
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


class ApprovedItemBody(ServerBody):
    reference: KnowledgeReferenceBody
    kind: ProposalKind
    content: StrictStr
    current: StrictBool
    # 업무가 아닌 항목은 서버가 셋을 null 로 주거나 아예 뺍니다(APP-568 계약 예시). 둘 다 같은 뜻입니다.
    task_status: TaskStatus | None = None
    assignee_text: StrictStr | None = None
    due_text: StrictStr | None = None
    evidence: list[KnowledgeTsid]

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


class ApprovedRelationBody(ServerBody):
    current: StrictBool
    id: KnowledgeTsid
    source: KnowledgeReferenceBody
    target: KnowledgeReferenceBody
    kind: StrictStr
    label: StrictStr
    definition_version: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]
    reason: StrictStr
    conditions: StrictStr | None
    evidence: list[KnowledgeTsid]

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


class KnowledgeResponseBody(ServerBody):
    success: StrictBool
    data: dict[str, object] | None
    error: dict[str, object] | None
