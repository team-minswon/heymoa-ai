"""회의 뒤 관계 다듬기의 입력·호출·결과 모양입니다. 계산은 `meeting_relation_refinement` 가 합니다."""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.agenda import UnitFailure
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInput,
    MeetingProposal,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.result import MeetingRelation
from heymoa.domain.value_objects.meeting_relation import RelationJudgment

__all__ = [
    "ChallengeDraft",
    "InheritedRelations",
    "LinkDraft",
    "LinkDrafts",
    "LinkInput",
    "LinkOutcome",
    "LinkPurpose",
    "RefinedRelations",
    "RefinementReport",
    "RelationCluster",
]


@dataclass(frozen=True, slots=True)
class InheritedRelations:
    """실시간 원장에서 이어받은 초안입니다. 판은 이번 job 의 현재 판으로 다시 붙였습니다."""

    drafts: tuple[MeetingRelation, ...]
    """다듬을 초안입니다. 사람이 판단한 관계는 들지 않습니다."""
    approved: tuple[MeetingRelation, ...] = ()
    """사람이 승인한 관계입니다. 다듬기가 덮지 않고 그대로 냅니다."""
    rejected: frozenset[frozenset[ProposalReference]] = frozenset()
    """사람이 기각한 쌍입니다. 다듬기가 다시 만들지 않습니다."""


@dataclass(frozen=True, slots=True)
class RelationCluster:
    """부모 관계로 이어진 명제 덩어리입니다. 혼자인 결정·현안·안건은 한 명짜리 덩어리입니다."""

    members: tuple[ProposalReference, ...]
    """발화 순입니다."""
    representative: ProposalReference
    """가장 위의 결정, 없으면 현안, 없으면 가장 이른 명제입니다."""
    drafts: tuple[MeetingRelation, ...]
    """두 끝이 덩어리 안에 있는 초안입니다. 곁가지도 듭니다."""


class LinkPurpose(StrEnum):
    REFINE = "refine"
    """덩어리 하나를 다듬습니다."""
    ATTACH = "attach"
    """혼자인 명제를 대표에 잇습니다."""
    CONNECT = "connect"
    """대표끼리 잇습니다."""


@dataclass(frozen=True, slots=True)
class LinkInput:
    """다듬기 호출 하나의 입력입니다. 모델은 `proposals` 순서의 번호(P1…)로 명제를 부릅니다."""

    meeting: MeetingInput
    purpose: LinkPurpose
    proposals: tuple[MeetingProposal, ...]
    children: tuple[ProposalReference, ...]
    """부모를 정할 명제입니다."""
    parents: tuple[ProposalReference, ...]
    """부모가 될 수 있는 명제입니다."""
    drafts: tuple[MeetingRelation, ...] = ()

    def __post_init__(self) -> None:
        shown = {p.reference for p in self.proposals}
        if not self.children or not set(self.children) | set(self.parents) <= shown:
            raise ValueError("다듬기 호출의 자식·부모는 입력 명제여야 하고 자식이 있어야 합니다")


@dataclass(frozen=True, slots=True)
class LinkDraft:
    """자식 하나의 부모입니다. 번호는 입력 명제 순 1 부터이고 부모가 없으면 `parent` 가 None 입니다."""

    child: int
    parent: int | None
    kind: str | None
    judgment: RelationJudgment
    reason: str
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ChallengeDraft:
    source: int
    target: int
    reason: str
    citations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class LinkDrafts:
    links: tuple[LinkDraft, ...]
    challenges: tuple[ChallengeDraft, ...]
    rejected: int = 0
    """출력 스키마를 어겨 옮기지 못한 항목 수입니다."""


@dataclass(frozen=True, slots=True)
class LinkOutcome:
    """호출 하나의 결과입니다. 실패했으면 `drafts` 가 None 이고 사유가 남습니다."""

    drafts: LinkDrafts | None
    failure: UnitFailure | None


@dataclass(frozen=True, slots=True)
class RefinementReport:
    inherited: int
    """초안 그대로 남은 관계 수입니다."""
    cut: int
    """끊은 초안 수입니다."""
    changed: int
    """같은 쌍에서 종류를 바꾼 초안 수입니다."""
    filled: int
    """초안에 부모가 없던 명제에 새로 채운 부모 수입니다."""
    cluster_sizes: tuple[int, ...]
    """두 명 이상인 덩어리의 크기입니다. 다듬기 전 기준입니다."""
    calls: int
    failures: tuple[UnitFailure, ...]
    dropped: int
    """규칙에 안 맞아 버린 모델 판정 수입니다."""
    ledger_failed: bool = False
    """원장을 못 읽어 초안 없이 다듬었는가입니다."""


@dataclass(frozen=True, slots=True)
class RefinedRelations:
    relations: tuple[MeetingRelation, ...]
    report: RefinementReport
