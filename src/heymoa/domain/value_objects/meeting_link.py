"""회의 간 연결의 관계와, 관계마다 연결을 내기 위해 「예」여야 하는 조건입니다.

모델의 관계 라벨을 그대로 믿지 않습니다. 사람 검토가 없어서 틀린 연결이 연결 없음보다 나쁘므로,
검증 단계가 조건마다 답하면 이 규칙이 연결을 낼지 정합니다.
"""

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


class LinkAnswer(StrEnum):
    YES = "예"
    NO = "아니오"
    UNKNOWN = "모름"


class LinkFate(StrEnum):
    """이번 명제가 지난 항목에 대해 갖는 관계입니다. 값은 server 에 보내는 kind 이름입니다."""

    SUPERSEDES = "SUPERSEDES"
    CANCELS = "CANCELS"
    COMPLETES = "COMPLETES"
    RESOLVES = "RESOLVES"
    SUCCEEDS = "SUCCEEDS"
    REINFORCES = "REINFORCES"
    DEPENDS_ON = "DEPENDS_ON"
    RESTATES = "RESTATES"
    NEW = "NEW"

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
"""화면에 내는 넷만 둡니다. 나머지는 후보 단계에서 버려 검증하지 않습니다(10-12 사용자 결정)."""
