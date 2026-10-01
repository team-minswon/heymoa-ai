"""회의 요약이 명제를 묶고 골격에 앉히는 규칙입니다. 프레임워크도 서버도 없이 참인 문장만 둡니다."""

from enum import StrEnum

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus

__all__ = [
    "ATTACHED_KINDS",
    "CENTER_KINDS",
    "CONCLUSION_KINDS",
    "MEMBER_KIND_ORDER",
    "SkeletonSlot",
    "is_unresolved",
    "member_rank",
]

MEMBER_KIND_ORDER: tuple[ProposalKind, ...] = (
    ProposalKind.AGENDA,
    ProposalKind.DECISION,
    ProposalKind.ACTION_ITEM,
    ProposalKind.ISSUE,
    ProposalKind.QUESTION,
    ProposalKind.STATUS_REPORT,
    ProposalKind.INSIGHT,
)
"""클러스터 안 명제의 종류 순입니다. 안건은 뿌리라 보통 구성원이 아니고, 소속 없는 안건만 관계 없는 묶음의 구성원입니다."""

CONCLUSION_KINDS = frozenset({ProposalKind.DECISION, ProposalKind.ACTION_ITEM})
"""회의가 낸 결론으로 세는 종류입니다."""

CENTER_KINDS = frozenset({ProposalKind.DECISION, ProposalKind.ISSUE})
"""안건 없는 묶음의 가운데가 될 수 있는 종류입니다. 관계 어휘가 결정과 이슈로 모입니다."""

ATTACHED_KINDS = frozenset({ProposalKind.INSIGHT, ProposalKind.STATUS_REPORT})
"""관계로 다른 명제 밑에 앉는 종류입니다. 앉을 자리가 없으면 observations 에 남습니다."""


def member_rank(kind: ProposalKind) -> int:
    return MEMBER_KIND_ORDER.index(kind)


def is_unresolved(kind: ProposalKind, status: ProposalStatus) -> bool:
    """결론 없이 남은 질문·이슈입니다. 해결된 질문은 남기되 미결로 세지 않습니다."""
    return kind in (ProposalKind.QUESTION, ProposalKind.ISSUE) and status is ProposalStatus.OPEN


class SkeletonSlot(StrEnum):
    """관계 종류가 붙인 명제를 앉히는 골격 칸입니다. 칸의 주인 종류가 관계의 어느 끝인지 정합니다."""

    DECISION_INSIGHTS = "DECISION_INSIGHTS"
    ACTION_PROGRESS = "ACTION_PROGRESS"
    ISSUE_BACKGROUND = "ISSUE_BACKGROUND"
    ISSUE_RESOLVED_BY = "ISSUE_RESOLVED_BY"

    @property
    def owner(self) -> ProposalKind:
        return _OWNERS[self]

    @classmethod
    def of(cls, relation: MeetingRelationKind, source: ProposalKind) -> "SkeletonSlot | None":
        """관계 종류와 출발 종류가 앉히는 칸입니다. 이슈가 결정을 받치는 근거면 이슈의 배경 칸입니다."""
        if relation is MeetingRelationKind.SUPPORTS and source is ProposalKind.ISSUE:
            return SkeletonSlot.ISSUE_BACKGROUND
        return _SLOTS.get(relation)


_SLOTS = {
    MeetingRelationKind.SUPPORTS: SkeletonSlot.DECISION_INSIGHTS,
    MeetingRelationKind.UPDATES: SkeletonSlot.ACTION_PROGRESS,
    MeetingRelationKind.ADDRESSES: SkeletonSlot.ISSUE_RESOLVED_BY,
}
"""관계 종류가 앉히는 칸입니다. 칸의 주인 종류가 관계의 어느 끝인지 정합니다."""
_OWNERS = {
    SkeletonSlot.DECISION_INSIGHTS: ProposalKind.DECISION,
    SkeletonSlot.ACTION_PROGRESS: ProposalKind.ACTION_ITEM,
    SkeletonSlot.ISSUE_BACKGROUND: ProposalKind.ISSUE,
    SkeletonSlot.ISSUE_RESOLVED_BY: ProposalKind.ISSUE,
}
