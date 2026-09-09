from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "ApprovedReference",
    "ApprovedEvidence",
    "ApprovedItem",
    "ApprovedRelation",
    "ProjectSnapshot",
    "ProjectInput",
    "TaskStatus",
]


class TaskStatus(StrEnum):
    OPEN = "OPEN"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class ApprovedReference:
    id: Tsid
    revision: int
    category: Literal["APPROVED"] = field(default="APPROVED", init=False)

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("승인항목 revision은 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class ApprovedEvidence:
    id: Tsid
    note_id: Tsid
    segment_id: Tsid
    text: str
    original: ProposalReference | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("승인 근거의 원본 발화가 비었습니다")


@dataclass(frozen=True, slots=True)
class ApprovedItem:
    reference: ApprovedReference
    kind: ProposalKind
    content: str
    current: bool
    task_status: TaskStatus | None
    assignee: str | None
    due: str | None
    evidence: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("승인항목 내용은 비어 있을 수 없습니다")
        if (self.kind is ProposalKind.ACTION_ITEM) != (self.task_status is not None):
            raise ValueError("업무 상태는 승인된 할 일에만 필요합니다")
        if any(value is not None and not value.strip() for value in (self.assignee, self.due)):
            raise ValueError("담당·기한 원문은 빈 문자열 대신 미확인을 구분해야 합니다")


@dataclass(frozen=True, slots=True)
class ApprovedRelation:
    id: Tsid
    source: ApprovedReference
    target: ApprovedReference
    kind: str
    label: str
    definition_version: int
    reason: str
    evidence: tuple[Tsid, ...]
    conditions: str | None = None

    def __post_init__(self) -> None:
        if self.source.id == self.target.id or self.definition_version < 1:
            raise ValueError("승인 관계의 끝점·정의 버전이 올바르지 않습니다")
        if any(not value.strip() for value in (self.kind, self.label, self.reason)):
            raise ValueError("승인 관계의 생성 당시 설명이 필요합니다")
        if self.conditions is not None and not self.conditions.strip():
            raise ValueError("승인 관계의 조건은 빈 문자열일 수 없습니다")


@dataclass(frozen=True, slots=True)
class ProjectSnapshot:
    project_id: Tsid
    description: str | None
    description_revision: int
    approval_version: int
    complete: bool
    consistent: bool
    items: tuple[ApprovedItem, ...]
    relations: tuple[ApprovedRelation, ...]
    evidence: tuple[ApprovedEvidence, ...]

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
        supported: tuple[ApprovedItem | ApprovedRelation, ...] = (*self.items, *self.relations)
        for item in supported:
            if len(item.evidence) != len(set(item.evidence)) or not set(item.evidence) <= evidence:
                raise ValueError("승인 근거 참조가 중복되거나 원본에 없습니다")
        for relation in self.relations:
            if not {relation.source, relation.target} <= references:
                raise ValueError("승인 관계의 끝점·revision이 원본에 없습니다")

    @property
    def current_items(self) -> tuple[ApprovedItem, ...]:
        return tuple(item for item in self.items if item.current)

    @property
    def current_relations(self) -> tuple[ApprovedRelation, ...]:
        references = {item.reference for item in self.current_items}
        return tuple(item for item in self.relations if {item.source, item.target} <= references)

    @property
    def current_evidence(self) -> tuple[ApprovedEvidence, ...]:
        ids = {evidence for item in self.current_items for evidence in item.evidence}
        ids.update(evidence for item in self.current_relations for evidence in item.evidence)
        return tuple(item for item in self.evidence if item.id in ids)

    def item_numbers(self) -> OrdinalTable[ApprovedReference]:
        """모델이 보는 현재 승인항목 번호표입니다. 렌더와 되돌리기가 같은 표를 봅니다."""
        return OrdinalTable(item.reference for item in self.current_items)

    def evidence_numbers(self) -> OrdinalTable[Tsid]:
        return OrdinalTable(item.id for item in self.current_evidence)


@dataclass(frozen=True, slots=True)
class ProjectInput:
    project: ProjectSnapshot
    meeting: MeetingInput | None = None
    related: tuple[ProjectSnapshot, ...] = ()
    """프로젝트 간 연결에서 함께 읽는 다른 프로젝트들입니다. 각각 자기 승인 버전을 갖습니다."""

    def __post_init__(self) -> None:
        if self.meeting is not None:
            if self.meeting.project_id != self.project.project_id:
                raise ValueError("비교할 회의와 승인본의 프로젝트가 다릅니다")
            if self.meeting.review is None:
                raise ValueError("프로젝트 비교에는 현재 검토본이 필요합니다")
            if self.related:
                raise ValueError("회의 비교와 프로젝트 간 연결은 한 입력에 같이 오지 않습니다")
        ids = [snapshot.project_id for snapshot in self.snapshots]
        if len(ids) != len(set(ids)):
            raise ValueError("프로젝트 간 연결의 프로젝트가 중복되었습니다")

    @property
    def snapshots(self) -> tuple[ProjectSnapshot, ...]:
        """모델이 보는 프로젝트 전부입니다. 순서가 곧 번호입니다."""
        return (self.project, *self.related)

    def project_numbers(self) -> OrdinalTable[Tsid]:
        return OrdinalTable(snapshot.project_id for snapshot in self.snapshots)

    def snapshot_of(self, project_id: Tsid) -> ProjectSnapshot:
        for snapshot in self.snapshots:
            if snapshot.project_id == project_id:
                return snapshot
        raise ValueError("프로젝트 간 연결의 프로젝트가 입력에 없습니다")
