from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["ProjectRelationKind"]


@dataclass(frozen=True, slots=True)
class ProjectRelationDefinition:
    label: str
    version: int = 1


class ProjectRelationKind(StrEnum):
    REPLACES = "REPLACES"
    COEXISTS = "COEXISTS"
    CONFLICTS_WITH = "CONFLICTS_WITH"
    REFINES = "REFINES"
    COMPLETES = "COMPLETES"
    CANCELS = "CANCELS"
    MENTIONS = "MENTIONS"

    @property
    def definition(self) -> ProjectRelationDefinition:
        return _DEFINITIONS[self]

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        """이번 검토 항목에서 이전 승인항목으로 이어지는 방향입니다."""
        if self is self.MENTIONS:
            return source is target
        if self in (self.COMPLETES, self.CANCELS):
            return target is ProposalKind.ACTION_ITEM and source in (
                ProposalKind.ACTION_ITEM,
                ProposalKind.DECISION,
                ProposalKind.STATUS_REPORT,
            )
        if self is self.REFINES:
            return source is target and target in (ProposalKind.DECISION, ProposalKind.ACTION_ITEM)
        return source is ProposalKind.DECISION and target is ProposalKind.DECISION


_DEFINITIONS = {
    ProjectRelationKind.REPLACES: ProjectRelationDefinition("대체"),
    ProjectRelationKind.COEXISTS: ProjectRelationDefinition("공존"),
    ProjectRelationKind.CONFLICTS_WITH: ProjectRelationDefinition("충돌"),
    ProjectRelationKind.REFINES: ProjectRelationDefinition("보강"),
    ProjectRelationKind.COMPLETES: ProjectRelationDefinition("완료"),
    ProjectRelationKind.CANCELS: ProjectRelationDefinition("취소"),
    ProjectRelationKind.MENTIONS: ProjectRelationDefinition("재언급"),
}
