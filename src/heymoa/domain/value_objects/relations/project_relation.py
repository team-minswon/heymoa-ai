from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = ["SOURCE_KINDS", "ProjectRelationKind"]

SOURCE_KINDS = (
    ProposalKind.DECISION,
    ProposalKind.ACTION_ITEM,
    ProposalKind.ISSUE,
    ProposalKind.QUESTION,
    ProposalKind.STATUS_REPORT,
)
"""프로젝트 항목과 견주는 이번 회의 명제 종류입니다."""


@dataclass(frozen=True, slots=True)
class ProjectRelationDefinitionVo:
    label: str
    version: int = 1
    ends_target: bool = False
    """옛 노드를 끝내자는 관계인지 나타냅니다."""
    task_status: TaskStatus | None = None
    """도착 할 일을 이 상태로 바꾸자는 관계입니다."""


class ProjectRelationKind(StrEnum):
    REPLACES = "REPLACES"
    COEXISTS = "COEXISTS"
    CONFLICTS_WITH = "CONFLICTS_WITH"
    REFINES = "REFINES"
    COMPLETES = "COMPLETES"
    CANCELS = "CANCELS"
    MENTIONS = "MENTIONS"

    @property
    def definition(self) -> ProjectRelationDefinitionVo:
        return _DEFINITIONS[self]

    def accepts(self, source: ProposalKind, target: ProposalKind) -> bool:
        """이번 검토 항목에서 이전 승인 항목으로 이 관계를 이을 수 있는지 판정합니다."""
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

    def is_ending(self, target: ProposalKind) -> bool:
        """도착 노드를 끝내자는 관계인지 판정합니다. 도착이 할 일이면 끝내지 않고 상태를 바꿉니다."""
        return self.definition.ends_target and target is not ProposalKind.ACTION_ITEM

    @property
    def task_status(self) -> TaskStatus | None:
        """도착 할 일을 이 상태로 바꾸자는 관계면 그 상태입니다."""
        return self.definition.task_status


_DEFINITIONS = {
    ProjectRelationKind.REPLACES: ProjectRelationDefinitionVo("대체", ends_target=True),
    ProjectRelationKind.COEXISTS: ProjectRelationDefinitionVo("공존"),
    ProjectRelationKind.CONFLICTS_WITH: ProjectRelationDefinitionVo("충돌"),
    ProjectRelationKind.REFINES: ProjectRelationDefinitionVo("보강", ends_target=True),
    ProjectRelationKind.COMPLETES: ProjectRelationDefinitionVo(
        "완료", task_status=TaskStatus.COMPLETED
    ),
    ProjectRelationKind.CANCELS: ProjectRelationDefinitionVo(
        "취소", task_status=TaskStatus.CANCELLED
    ),
    ProjectRelationKind.MENTIONS: ProjectRelationDefinitionVo("재언급"),
}
