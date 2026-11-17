"""같은·이전 회의와 승격 항목에 공통으로 쓰는 관계 종류·질문 답·조건표입니다."""

from collections.abc import Mapping
from enum import StrEnum

from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["LinkAnswer", "LinkCondition", "LinkFate"]


class LinkCondition(StrEnum):
    SAME_TARGET = "same_target"
    TEAM_DECIDED = "team_decided"
    CLOSED = "closed"
    INCOMPATIBLE = "incompatible"
    REPLACES = "replaces"
    """앞 결정을 구체적인 다른 방안으로 대체하기로 정했다는 명시적 근거입니다."""
    CANCELS = "cancels"
    CONTINUES = "continues"
    """실행·구체화·중복을 제외하고 같은 대상을 계속 논의하는 근거입니다."""


class LinkAnswer(StrEnum):
    YES = "예"
    NO = "아니오"
    UNKNOWN = "모름"


class LinkFate(StrEnum):
    """이번 명제가 지난 항목에 대해 갖는 관계입니다. 값은 server 에 보내는 kind 이름입니다."""

    SUPERSEDES = "SUPERSEDES"
    CONFLICTS_WITH = "CONFLICTS_WITH"
    CANCELS = "CANCELS"
    COMPLETES = "COMPLETES"
    RESOLVES = "RESOLVES"
    SUCCEEDS = "SUCCEEDS"
    REINFORCES = "REINFORCES"
    DEPENDS_ON = "DEPENDS_ON"
    RESTATES = "RESTATES"
    NEW = "NEW"

    def is_strong(self) -> bool:
        return self in _CONDITIONS and self is not LinkFate.SUCCEEDS

    def accepts_pair(self, source: ProposalKind, target: ProposalKind) -> bool:
        """이 관계가 두 명제 종류 사이에 성립할 수 있는지 판정합니다.

        Args:
            source: 뒤 명제의 종류입니다.
            target: 앞 명제의 종류입니다.
        """
        if target in (ProposalKind.QUESTION, ProposalKind.ISSUE):
            return source is ProposalKind.DECISION and self in (
                LinkFate.RESOLVES,
                LinkFate.SUCCEEDS,
            )
        if source is ProposalKind.DECISION and target is ProposalKind.ACTION_ITEM:
            return self is LinkFate.CANCELS
        if source is not target or source not in (ProposalKind.DECISION, ProposalKind.ACTION_ITEM):
            return False
        if self is LinkFate.SUPERSEDES:
            return source is ProposalKind.DECISION
        return self in (LinkFate.CANCELS, LinkFate.CONFLICTS_WITH, LinkFate.SUCCEEDS)

    @classmethod
    def from_answers(
        cls,
        source: ProposalKind,
        target: ProposalKind,
        answers: Mapping[LinkCondition, LinkAnswer],
    ) -> "LinkFate | None":
        """질문 답을 조건표 순서로 보고 관계를 판정합니다. 빠진 답과 모름은 예로 보지 않습니다.

        Returns:
            맞는 관계가 없으면 None 입니다.
        """
        for fate, conditions in _CONDITIONS.items():
            if fate.accepts_pair(source, target) and all(
                answers.get(condition) is LinkAnswer.YES for condition in conditions
            ):
                return fate
        return None


_CONDITIONS: Mapping[LinkFate, tuple[LinkCondition, ...]] = {
    LinkFate.RESOLVES: (
        LinkCondition.SAME_TARGET,
        LinkCondition.TEAM_DECIDED,
        LinkCondition.CLOSED,
    ),
    LinkFate.SUPERSEDES: (
        LinkCondition.SAME_TARGET,
        LinkCondition.TEAM_DECIDED,
        LinkCondition.INCOMPATIBLE,
        LinkCondition.REPLACES,
    ),
    LinkFate.CANCELS: (
        LinkCondition.SAME_TARGET,
        LinkCondition.TEAM_DECIDED,
        LinkCondition.CANCELS,
    ),
    LinkFate.CONFLICTS_WITH: (LinkCondition.SAME_TARGET, LinkCondition.INCOMPATIBLE),
    LinkFate.SUCCEEDS: (LinkCondition.SAME_TARGET, LinkCondition.CONTINUES),
}
