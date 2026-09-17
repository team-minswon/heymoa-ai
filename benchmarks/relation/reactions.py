"""생애주기 시뮬레이터의 원장입니다. 반응 규칙은 제품 코드(`services/relations/lifecycle.py`)를 부릅니다.

규칙을 여기서 다시 구현하지 않습니다. 이 모듈은 명제의 종류·판을 들고 사건을 쌓는 일만 합니다.
"""

from collections.abc import Mapping

from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.lifecycle import (
    ObservedChange,
    RelationContext,
    decide_relation,
    propose_relation,
    react_to_change,
    rejected_evidence,
    rejudge_relation,
    withdraw_relation,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    RelationEdge,
    RelationEvent,
    RelationState,
    RelationStatus,
    fold_relation_events,
)

__all__ = ["EdgeLedger", "view_status"]


def view_status(state: RelationState) -> str:
    """시나리오가 채점하는 모습입니다. 열린 관계는 재확인 표시로만 가릅니다."""
    if state.status.is_closed():
        return state.status.value
    return "FLAGGED" if state.needs_recheck else "ACTIVE"


class EdgeLedger:
    def __init__(self, policy: RelationPolicy, kinds: Mapping[str, str]) -> None:
        self.events: list[RelationEvent] = []
        self.blocked_reproposals = 0
        self._policy = policy
        self._kinds = {item: ProposalKind(kind) for item, kind in kinds.items()}
        self._revisions: dict[str, int] = {}

    def states(self) -> dict[RelationEdge, RelationState]:
        return fold_relation_events(self.events)

    def readable_edges(self) -> list[RelationEdge]:
        """감독이 읽을 수 있는 관계입니다(D3)."""
        return [
            edge
            for edge, state in self.states().items()
            if state.status in self._policy.readable_statuses and not state.needs_recheck
        ]

    def add_proposition(self, proposition: str, kind: str) -> None:
        self._kinds[proposition] = ProposalKind(kind)

    def assert_edge(self, edge: RelationEdge, evidence: str) -> None:
        context = self._context()
        if (edge, evidence) in context.rejected_evidence:
            self.blocked_reproposals += 1
            return
        self.events += propose_relation(context, edge, evidence, self._policy)

    def change_endpoint(self, change: ObservedChange, new_kind: str | None = None) -> None:
        self._revisions[change.proposition] = self._revisions.get(change.proposition, 1) + 1
        if new_kind is not None:
            self._kinds[change.proposition] = ProposalKind(new_kind)
        self.events += react_to_change(self._context(), change, self._policy)

    def rejudge(self, edge: RelationEdge, keep: bool) -> None:
        """재판정 대기는 열린 관계만 꺼냅니다."""
        if not self.states()[edge].status.is_closed():
            self.events.append(rejudge_relation(self._context(), edge, keep))

    def withdraw(self, edge: RelationEdge, evidence: str) -> None:
        if not self.states()[edge].status.is_closed():
            self.events.append(withdraw_relation(self._context(), edge, evidence))

    def decide(self, edge: RelationEdge, approve: bool) -> None:
        """검토 화면은 무효가 된 관계를 내보이지 않습니다."""
        if self.states()[edge].status is not RelationStatus.INVALID:
            self.events.append(decide_relation(self._context(), edge, approve))

    def _context(self) -> RelationContext:
        revisions = {item: self._revisions.get(item, 1) for item in self._kinds}
        return RelationContext(
            self.states(), self._kinds, revisions, rejected_evidence(self.events)
        )
