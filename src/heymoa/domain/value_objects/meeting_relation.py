from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["MeetingRelationKind", "RelationJudgment"]


# 방향과 판단 상태는 같은 관계 제안의 어휘이므로 함께 둡니다.
class MeetingRelationKind(StrEnum):
    EXECUTES = "EXECUTES"
    BACKGROUND = "BACKGROUND"
    RESOLVES = "RESOLVES"
    RESPONDS_TO = "RESPONDS_TO"

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        return (source, target) == _ENDPOINT_KINDS[self]


class RelationJudgment(StrEnum):
    PROPOSED = "PROPOSED"
    UNCERTAIN = "UNCERTAIN"


# APP-463의 네 관계 방향입니다. 모델 정책으로 유형을 확대하지 않습니다.
_ENDPOINT_KINDS = {
    MeetingRelationKind.EXECUTES: (ProposalKind.DECISION, ProposalKind.ACTION_ITEM),
    MeetingRelationKind.BACKGROUND: (ProposalKind.ISSUE, ProposalKind.DECISION),
    MeetingRelationKind.RESOLVES: (ProposalKind.DECISION, ProposalKind.ISSUE),
    MeetingRelationKind.RESPONDS_TO: (ProposalKind.ISSUE, ProposalKind.ACTION_ITEM),
}
