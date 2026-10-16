"""같은·이전 회의와 승격 항목에 공통으로 쓰는 관계 종류·질문 답·조건표입니다."""

from collections.abc import Mapping
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["LinkAnswer", "LinkCondition", "LinkFate"]


class LinkCondition(StrEnum):
    SAME_TARGET = "same_target"
    SPECIFIC_TARGET = "specific_target"
    TEAM_DECIDED = "team_decided"
    CLOSED = "closed"
    SAME_EVENT = "same_event"
    STATE_CHANGED = "state_changed"
    INCOMPATIBLE = "incompatible"
    REPLACES = "replaces"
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
        """source는 뒤 명제, target은 앞 명제의 종류입니다. 결정→할 일은 취소만 허용합니다."""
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
        """조건표 순서로 판정합니다. 빠진 답과 모름은 예로 보지 않습니다."""
        for fate, conditions in _CONDITIONS.items():
            if fate.accepts_pair(source, target) and all(
                answers.get(condition) is LinkAnswer.YES for condition in conditions
            ):
                return fate
        return None

    def is_shown(self) -> bool:
        """사용자 행동을 바꿀 만큼 믿을 수 있어 화면에 내는 관계(바꿈·닫음)인지 봅니다."""
        return self in _REQUIRED

    def on_target(self, kind: ProposalKind) -> "LinkFate":
        """지난 결정에 붙은 완료는 승계입니다. 결정은 구현돼도 계속 유효하기 때문입니다."""
        if self is LinkFate.COMPLETES and kind is ProposalKind.DECISION:
            return LinkFate.SUCCEEDS
        return self

    def blocked_by(self, answers: Mapping[LinkCondition, LinkAnswer]) -> tuple[LinkCondition, ...]:
        """「예」가 아니어서 이 관계를 막는 조건입니다. 비어 있으면 연결을 냅니다."""
        return tuple(
            condition
            for condition in _REQUIRED.get(self, ())
            if answers.get(condition) is not LinkAnswer.YES
        )


_REQUIRED: Mapping[LinkFate, tuple[LinkCondition, ...]] = {
    LinkFate.SUPERSEDES: (LinkCondition.SAME_TARGET, LinkCondition.TEAM_DECIDED),
    LinkFate.CANCELS: (LinkCondition.SAME_TARGET, LinkCondition.TEAM_DECIDED),
    LinkFate.COMPLETES: (LinkCondition.SAME_TARGET, LinkCondition.CLOSED),
    LinkFate.RESOLVES: (LinkCondition.SAME_TARGET, LinkCondition.CLOSED),
}
"""옛 후보·검증 경로의 조건입니다. 그 호출자를 전환할 때 함께 제거합니다."""

# APP-604의 확정 조건표입니다. 앞 조건이 뒤 조건보다 우선합니다.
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
