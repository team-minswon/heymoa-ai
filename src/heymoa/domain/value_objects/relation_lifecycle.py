"""관계 한 건의 이력과 현재 상태입니다.

관계는 명제의 정체성에 걸리고, 판정할 때 두 끝점의 판을 기록합니다. 이력은 추가만 하고 현재
상태는 이력을 처음부터 접어 계산합니다. 설계 근거는 PRO-48 PRD의 "관계의 생성과 생애주기"입니다.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from heymoa.domain.value_objects.change import Operation

__all__ = [
    "Actor",
    "EndpointChange",
    "Reaction",
    "RelationEdgeVo",
    "RelationEventVo",
    "RelationEventType",
    "RelationHistoryError",
    "RelationOriginVo",
    "RelationStateVo",
    "RelationStatus",
    "fold_relation_events",
    "split_foldable_events",
]


class RelationEventType(StrEnum):
    ASSERTED = "ASSERTED"
    FLAGGED = "FLAGGED"
    """재확인 필요 표시입니다. 상태는 그대로 두고 표시만 켭니다."""
    REJUDGED = "REJUDGED"
    INVALIDATED = "INVALIDATED"
    WITHDRAWN = "WITHDRAWN"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    DIFF_FOR_REVIEW = "DIFF_FOR_REVIEW"
    """사람이 판단한 관계에 AI가 다른 결과를 낸 기록입니다. 상태를 바꾸지 않습니다."""

    def is_human_decision(self) -> bool:
        return self in (RelationEventType.APPROVED, RelationEventType.REJECTED)


class RelationStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    INVALID = "INVALID"
    WITHDRAWN = "WITHDRAWN"

    def is_closed(self) -> bool:
        """새 사건이 이 관계를 다시 살리려면 새 제안이 있어야 하는 상태입니다."""
        return self in (RelationStatus.REJECTED, RelationStatus.INVALID, RelationStatus.WITHDRAWN)


class Actor(StrEnum):
    AI = "AI"
    USER = "USER"


class EndpointChange(StrEnum):
    """관계의 끝점 명제에 일어나는 변화입니다."""

    @classmethod
    def of_operation(cls, operation: Operation) -> "EndpointChange | None":
        """원장 변경이 끝점에 주는 변화입니다. 명제를 새로 세우는 변경은 끝점 변화가 아닙니다."""
        return _OPERATION_CHANGES.get(operation)

    AMEND = "AMEND"
    REAFFIRM = "REAFFIRM"
    RESOLVE = "RESOLVE"
    CORRECT = "CORRECT"
    USER_EDIT = "USER_EDIT"
    SUPERSEDED = "SUPERSEDED"
    RETRACT = "RETRACT"
    DELETE = "DELETE"
    KIND_CHANGE = "KIND_CHANGE"
    MERGE = "MERGE"


_OPERATION_CHANGES = {
    Operation.AMEND: EndpointChange.AMEND,
    Operation.CORRECT: EndpointChange.CORRECT,
    Operation.RETRACT: EndpointChange.RETRACT,
    Operation.RESOLVE: EndpointChange.RESOLVE,
    Operation.REAFFIRM: EndpointChange.REAFFIRM,
}
"""실시간 lane의 원장 변경이 끝점에 주는 변화입니다. `CREATE`는 명제를 새로 세우므로 없습니다."""


class Reaction(StrEnum):
    """끝점 변화에 관계가 보이는 반응입니다. 어느 변화에 어느 반응인지는 정책이 정합니다."""

    KEEP = "KEEP"
    REJUDGE = "REJUDGE"
    INVALIDATE = "INVALIDATE"
    REVALIDATE = "REVALIDATE"
    REPOINT = "REPOINT"


class RelationHistoryError(ValueError):
    """이력이 관계 생애주기 규칙을 어겼습니다."""


@dataclass(frozen=True, slots=True)
class RelationEdgeVo:
    source: str
    target: str
    kind: str

    def __post_init__(self) -> None:
        if not self.source or not self.target or not self.kind:
            raise ValueError("관계의 두 끝점과 종류는 비어 있을 수 없습니다")
        if self.source == self.target:
            raise ValueError("명제는 자기 자신과 관계를 맺을 수 없습니다")


@dataclass(frozen=True, slots=True)
class RelationOriginVo:
    """병합으로 옮겨 오기 전의 관계와 그때 두 끝점의 판입니다."""

    edge: RelationEdgeVo
    source_revision: int
    target_revision: int

    def __post_init__(self) -> None:
        if self.source_revision < 1 or self.target_revision < 1:
            raise ValueError("끝점 판은 1 이상입니다")


@dataclass(frozen=True, slots=True)
class RelationEventVo:
    type: RelationEventType
    edge: RelationEdgeVo
    actor: Actor
    source_revision: int
    target_revision: int
    reason: str = ""
    keep: bool = True
    """`REJUDGED`에서만 뜻이 있습니다. 재판정이 관계를 유지하는지입니다."""
    origin: RelationOriginVo | None = None
    """병합으로 옮겨 온 관계의 원래 끝점입니다."""

    def __post_init__(self) -> None:
        if self.source_revision < 1 or self.target_revision < 1:
            raise ValueError("끝점 판은 1 이상입니다")
        if self.type.is_human_decision() != (self.actor is Actor.USER):
            raise ValueError("승인·기각은 사람만, 그 밖의 사건은 AI만 냅니다")


@dataclass(frozen=True, slots=True)
class RelationStateVo:
    edge: RelationEdgeVo
    status: RelationStatus
    needs_recheck: bool
    human_decided: bool
    source_revision: int
    target_revision: int


def fold_relation_events(
    events: Iterable[RelationEventVo],
    onto: Mapping[RelationEdgeVo, RelationStateVo] | None = None,
) -> dict[RelationEdgeVo, RelationStateVo]:
    """이력을 순서대로 접어 관계마다 현재 상태를 냅니다.

    Args:
        onto: 앞 이력을 이미 접은 상태입니다. 주면 그 뒤에 `events` 만 이어 접습니다.

    Raises:
        RelationHistoryError: 제안 전에 다른 사건이 오거나, 사람이 판단한 관계의 상태를 AI 사건이
            바꾸려 하거나, 닫힌 관계에 제안 없이 사건이 오거나, 무효가 된 관계를 사람이 판단할
            때입니다. 사람은 기각·철회된 관계를 다시 판단할 수 있습니다.
    """
    states = dict(onto or {})
    for event in events:
        states[event.edge] = _fold(states.get(event.edge), event)
    return states


def split_foldable_events(
    events: Iterable[RelationEventVo],
) -> tuple[tuple[RelationEventVo, ...], tuple[RelationEventVo, ...]]:
    """순서대로 접으며 규칙을 어기는 사건을 빼, 접을 수 있는 사건과 뺀 사건으로 나눕니다.

    남은 사건은 `fold_relation_events` 가 언제나 접습니다. 바깥 원장에서 읽은 이력에 씁니다 — 우리가
    만드는 사건은 엄격한 접기가 그대로 막습니다.
    """
    states: dict[RelationEdgeVo, RelationStateVo] = {}
    kept: list[RelationEventVo] = []
    dropped: list[RelationEventVo] = []
    for event in events:
        try:
            states[event.edge] = _fold(states.get(event.edge), event)
        except RelationHistoryError:
            dropped.append(event)
            continue
        kept.append(event)
    return tuple(kept), tuple(dropped)


def _fold(current: RelationStateVo | None, event: RelationEventVo) -> RelationStateVo:
    if event.type is RelationEventType.ASSERTED:
        return _assert(current, event)
    if current is None:
        raise RelationHistoryError(f"{event.type} 이 제안 전에 왔습니다: {event.edge}")
    if event.type is RelationEventType.DIFF_FOR_REVIEW:
        return current
    if event.type.is_human_decision():
        if current.status is RelationStatus.INVALID:
            raise RelationHistoryError(f"무효가 된 관계는 판단할 수 없습니다: {event.edge}")
        return _decide(current, event)
    if current.status.is_closed():
        raise RelationHistoryError(f"닫힌 관계에 {event.type} 이 왔습니다: {event.edge}")
    if event.type is RelationEventType.FLAGGED:
        return replace(current, needs_recheck=True)
    if event.type is RelationEventType.INVALIDATED:
        return replace(current, status=RelationStatus.INVALID, needs_recheck=False)
    if current.human_decided:
        raise RelationHistoryError(f"사람이 판단한 관계를 AI {event.type} 이 바꾸려 했습니다")
    if event.type is RelationEventType.WITHDRAWN:
        return replace(current, status=RelationStatus.WITHDRAWN, needs_recheck=False)
    return _rejudge(current, event)


def _assert(current: RelationStateVo | None, event: RelationEventVo) -> RelationStateVo:
    if current is not None and not current.status.is_closed():
        raise RelationHistoryError(f"열린 관계를 다시 제안했습니다: {event.edge}")
    return RelationStateVo(
        event.edge,
        RelationStatus.PROPOSED,
        needs_recheck=False,
        human_decided=False,
        source_revision=event.source_revision,
        target_revision=event.target_revision,
    )


def _decide(current: RelationStateVo, event: RelationEventVo) -> RelationStateVo:
    approved = event.type is RelationEventType.APPROVED
    return replace(
        current,
        status=RelationStatus.APPROVED if approved else RelationStatus.REJECTED,
        needs_recheck=False,
        human_decided=True,
        source_revision=event.source_revision,
        target_revision=event.target_revision,
    )


def _rejudge(current: RelationStateVo, event: RelationEventVo) -> RelationStateVo:
    return replace(
        current,
        status=RelationStatus.PROPOSED if event.keep else RelationStatus.INVALID,
        needs_recheck=False,
        source_revision=event.source_revision,
        target_revision=event.target_revision,
    )
