from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus

__all__ = ["SOURCE_KINDS", "ProjectRelationKind"]

SOURCE_KINDS = (
    ProposalKind.DECISION,
    ProposalKind.ACTION_ITEM,
    ProposalKind.ISSUE,
    ProposalKind.QUESTION,
    ProposalKind.STATUS_REPORT,
)
"""프로젝트 항목과 견주는 이번 회의 명제 종류입니다. 현황은 할 일을 끝내는 길이라 견줍니다(APP-922).
안건·인사이트는 견주지 않습니다."""


@dataclass(frozen=True, slots=True)
class ProjectRelationDefinitionVo:
    label: str
    version: int = 1
    ends_target: bool = False
    """옛 노드를 끝내자는 관계입니다. 서버는 종류를 해석하지 않고 이 표시로 대체 제안을 보입니다."""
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

    def is_ending(self, target: ProposalKind) -> bool:
        """도착 노드를 끝내자는 관계인가입니다. 도착이 할 일이면 끝내지 않고 상태 변경으로 갑니다."""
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
