"""클러스터 하나의 단락 골격입니다. 관계로 칸을 채우고 미결을 셉니다. 모델 호출은 없습니다."""

from collections import defaultdict
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.summary import (
    ActionSlotDto,
    DecisionSlotDto,
    IssueSlotDto,
    MeetingClusterDto,
    ParagraphSlotsDto,
)
from heymoa.application.services.meeting_analysis.agenda.clusters import ClusterItems
from heymoa.domain.value_objects.meeting_summary import ATTACHED_KINDS, SkeletonSlot, is_unresolved
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["Skeleton", "build_skeleton"]


@dataclass(frozen=True, slots=True)
class Skeleton:
    slots: ParagraphSlotsDto
    open: tuple[ProposalReferenceDto, ...]


def build_skeleton(inputs: MeetingInputDto, cluster: MeetingClusterDto) -> Skeleton:
    """관계로 골격 칸을 채웁니다. 자리를 못 잡은 인사이트·현황은 observations 에 남습니다."""
    items = ClusterItems(inputs)
    attached: dict[tuple[SkeletonSlot, ProposalReferenceDto], list[ProposalReferenceDto]] = (
        defaultdict(list)
    )
    seated: set[ProposalReferenceDto] = set()
    for key in cluster.relations:
        slot = SkeletonSlot.of(key.kind, items.kind(key.source))
        if slot is None:
            continue
        owner, guest = (
            (key.target, key.source)
            if items.kind(key.target) is slot.owner
            else (key.source, key.target)
        )
        if items.kind(owner) is not slot.owner:
            continue
        attached[slot, owner].append(guest)
        seated.add(guest)
    members = [m.proposal for m in cluster.members]
    kinds = {m.proposal: m.kind for m in cluster.members}
    return Skeleton(
        ParagraphSlotsDto(
            tuple(
                DecisionSlotDto(ref, tuple(attached[SkeletonSlot.DECISION_INSIGHTS, ref]))
                for ref in members
                if kinds[ref] is ProposalKind.DECISION
            ),
            tuple(
                ActionSlotDto(ref, tuple(attached[SkeletonSlot.ACTION_PROGRESS, ref]))
                for ref in members
                if kinds[ref] is ProposalKind.ACTION_ITEM
            ),
            tuple(
                IssueSlotDto(
                    ref,
                    tuple(attached[SkeletonSlot.ISSUE_BACKGROUND, ref]),
                    tuple(attached[SkeletonSlot.ISSUE_RESOLVED_BY, ref]),
                )
                for ref in members
                if kinds[ref] is ProposalKind.ISSUE
            ),
            tuple(ref for ref in members if kinds[ref] in ATTACHED_KINDS and ref not in seated),
        ),
        tuple(ref for ref in members if is_unresolved(kinds[ref], items.status(ref))),
    )
