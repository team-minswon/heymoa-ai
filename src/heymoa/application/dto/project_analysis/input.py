from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from heymoa.application.dto.assignee import ProjectAssignee
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = [
    "ApprovedReferenceDto",
    "ApprovedEvidenceDto",
    "ApprovedItemDto",
    "ApprovedRelationDto",
    "ProjectSnapshotDto",
    "ProjectInputDto",
]


@dataclass(frozen=True, slots=True)
class ApprovedReferenceDto:
    id: Tsid
    revision: int
    category: Literal["APPROVED"] = field(default="APPROVED", init=False)

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("승인항목 revision은 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class ApprovedEvidenceDto:
    id: Tsid
    note_id: Tsid
    segment_id: Tsid
    text: str
    original: ProposalReferenceDto | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("승인 근거의 원본 발화가 비었습니다")


@dataclass(frozen=True, slots=True)
class ApprovedItemDto:
    reference: ApprovedReferenceDto
    kind: ProposalKind
    content: str
    current: bool
    task_status: TaskStatus | None
    assignee: ProjectAssignee | None
    due: date | None
    evidence: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("승인항목 내용은 비어 있을 수 없습니다")
        if (self.kind is ProposalKind.ACTION_ITEM) != (self.task_status is not None):
            raise ValueError("업무 상태는 승인된 할 일에만 필요합니다")
        if self.kind is not ProposalKind.ACTION_ITEM and (
            self.assignee is not None or self.due is not None
        ):
            raise ValueError("담당·기한은 할 일에만 둡니다")


@dataclass(frozen=True, slots=True)
class ApprovedRelationDto:
    id: Tsid
    source: ApprovedReferenceDto
    target: ApprovedReferenceDto
    kind: str
    label: str
    definition_version: int
    reason: str | None
    """회의에서 확정된 관계는 이유가 없고 근거도 비어 있습니다. 근거는 양 끝 항목의 것을 봅니다."""
    evidence: tuple[Tsid, ...]
    conditions: str | None = None

    def __post_init__(self) -> None:
        if self.source.id == self.target.id or self.definition_version < 1:
            raise ValueError("승인 관계의 끝점·정의 버전이 올바르지 않습니다")
        if any(not value.strip() for value in (self.kind, self.label)):
            raise ValueError("승인 관계의 생성 당시 설명이 필요합니다")
        if self.reason is not None and not self.reason.strip():
            raise ValueError("승인 관계의 이유는 빈 문자열일 수 없습니다")
        if self.conditions is not None and not self.conditions.strip():
            raise ValueError("승인 관계의 조건은 빈 문자열일 수 없습니다")


@dataclass(frozen=True, slots=True)
class ProjectSnapshotDto:
    project_id: Tsid
    description: str | None
    description_revision: int
    approval_version: int
    complete: bool
    consistent: bool
    items: tuple[ApprovedItemDto, ...]
    relations: tuple[ApprovedRelationDto, ...]
    evidence: tuple[ApprovedEvidenceDto, ...]

    def __post_init__(self) -> None:
        if min(self.description_revision, self.approval_version) < 0:
            raise ValueError("프로젝트 원본·승인 버전은 음수일 수 없습니다")
        for values in (
            [item.reference.id for item in self.items],
            [item.id for item in self.relations],
            [item.id for item in self.evidence],
        ):
            if len(values) != len(set(values)):
                raise ValueError("프로젝트 원본 식별자가 중복되었습니다")
        references = {item.reference for item in self.items}
        evidence = {item.id for item in self.evidence}
        supported: tuple[ApprovedItemDto | ApprovedRelationDto, ...] = (
            *self.items,
            *self.relations,
        )
        for item in supported:
            if len(item.evidence) != len(set(item.evidence)) or not set(item.evidence) <= evidence:
                raise ValueError("승인 근거 참조가 중복되거나 원본에 없습니다")
        for relation in self.relations:
            if not {relation.source, relation.target} <= references:
                raise ValueError("승인 관계의 끝점·revision이 원본에 없습니다")

    @property
    def current_items(self) -> tuple[ApprovedItemDto, ...]:
        return tuple(item for item in self.items if item.current)

    @property
    def current_relations(self) -> tuple[ApprovedRelationDto, ...]:
        references = {item.reference for item in self.current_items}
        return tuple(item for item in self.relations if {item.source, item.target} <= references)

    @property
    def current_evidence(self) -> tuple[ApprovedEvidenceDto, ...]:
        ids = {evidence for item in self.current_items for evidence in item.evidence}
        ids.update(evidence for item in self.current_relations for evidence in item.evidence)
        return tuple(item for item in self.evidence if item.id in ids)

    def item_numbers(self) -> OrdinalTable[ApprovedReferenceDto]:
        """모델이 보는 현재 승인항목 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
        return OrdinalTable(item.reference for item in self.current_items)

    def evidence_numbers(self) -> OrdinalTable[Tsid]:
        return OrdinalTable(item.id for item in self.current_evidence)


@dataclass(frozen=True, slots=True)
class ProjectInputDto:
    project: ProjectSnapshotDto
