"""간선 사건 원장과 현재 상태 projection입니다(결정 D1).

간선은 명제의 정체성에 걸리고 판정 당시 두 끝점의 판을 기록합니다. 원장은 추가만 하고,
현재 상태는 사건을 처음부터 접어 계산합니다.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum

__all__ = ["EdgeEvent", "EdgeKey", "EdgeState", "EventType", "Status", "project"]


class EventType(StrEnum):
    ASSERTED = "ASSERTED"
    FLAGGED = "FLAGGED"
    """재확인 필요 표시입니다. D1의 사건 목록에는 없어 시뮬레이터가 더했습니다."""
    REJUDGED = "REJUDGED"
    INVALIDATED = "INVALIDATED"
    WITHDRAWN = "WITHDRAWN"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    DIFF_FOR_REVIEW = "DIFF_FOR_REVIEW"
    """사람이 판단한 간선에 AI가 다른 결과를 낸 기록입니다. 상태를 바꾸지 않습니다(D4)."""


class Status(StrEnum):
    ACTIVE = "ACTIVE"
    FLAGGED = "FLAGGED"
    INVALID = "INVALID"
    WITHDRAWN = "WITHDRAWN"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class EdgeKey:
    source: str
    target: str
    relation: str


@dataclass(frozen=True, slots=True)
class EdgeEvent:
    type: EventType
    key: EdgeKey
    actor: str = "AI"
    reason: str = ""
    source_revision: int = 1
    target_revision: int = 1
    keep: bool = True
    """REJUDGED에서만 뜻이 있습니다. 재판정이 관계를 유지하는지입니다."""
    origin: EdgeKey | None = None
    """병합으로 옮겨 온 간선의 원래 끝점입니다."""


@dataclass(frozen=True, slots=True)
class EdgeState:
    key: EdgeKey
    status: Status
    human: str | None = None
    """사람의 마지막 판단입니다. APPROVED·REJECTED 이거나 없습니다."""
    source_revision: int = 1
    target_revision: int = 1
    reasons: tuple[str, ...] = field(default_factory=tuple)


def project(events: Iterable[EdgeEvent]) -> dict[EdgeKey, EdgeState]:
    """사건을 순서대로 접어 간선마다 현재 상태를 냅니다."""
    states: dict[EdgeKey, EdgeState] = {}
    for event in events:
        current = states.get(event.key)
        states[event.key] = _fold(current, event)
    return states


def _fold(current: EdgeState | None, event: EdgeEvent) -> EdgeState:
    if event.type is EventType.ASSERTED:
        return EdgeState(
            event.key,
            Status.ACTIVE,
            None if current is None else current.human,
            event.source_revision,
            event.target_revision,
        )
    if current is None:
        raise ValueError(f"{event.type} 이 ASSERTED 전에 왔습니다: {event.key}")
    reasons = (*current.reasons, f"{event.type}:{event.reason}")
    transitions: dict[EventType, EdgeState] = {
        EventType.FLAGGED: replace(current, status=_flagged(current), reasons=reasons),
        EventType.REJUDGED: replace(
            current,
            status=Status.ACTIVE if event.keep else Status.INVALID,
            source_revision=event.source_revision,
            target_revision=event.target_revision,
            reasons=reasons,
        ),
        EventType.INVALIDATED: replace(current, status=Status.INVALID, reasons=reasons),
        EventType.WITHDRAWN: replace(current, status=Status.WITHDRAWN, reasons=reasons),
        EventType.APPROVED: replace(
            current, status=Status.ACTIVE, human="APPROVED", reasons=reasons
        ),
        EventType.REJECTED: replace(
            current, status=Status.REJECTED, human="REJECTED", reasons=reasons
        ),
        EventType.DIFF_FOR_REVIEW: replace(current, reasons=reasons),
    }
    return transitions[event.type]


def _flagged(current: EdgeState) -> Status:
    return Status.FLAGGED if current.status is Status.ACTIVE else current.status
