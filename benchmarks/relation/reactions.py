"""끝점 변화·사람 판단·발화 철회에 간선 원장이 어떻게 반응하는지입니다(결정 D2~D5).

반응 규칙은 `relation-rules.yml`의 `lifecycle`이 정합니다. 이 모듈은 그 표를 사건으로 옮깁니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from benchmarks.relation.ledger import EdgeEvent, EdgeKey, EdgeState, EventType, Status, project
from benchmarks.retrieval.relation_rules import RULES_PATH, RuleSet

__all__ = ["CHANGE_KINDS", "EdgeLedger", "EndpointChange", "Lifecycle", "load_lifecycle"]

CHANGE_KINDS = (
    "AMEND",
    "REAFFIRM",
    "RESOLVE",
    "CORRECT",
    "USER_EDIT",
    "SUPERSEDED",
    "RETRACT",
    "DELETE",
    "KIND_CHANGE",
    "MERGE",
)
_REACTIONS = ("keep", "rejudge", "invalidate", "revalidate", "repoint")
_CLOSED = (Status.INVALID, Status.WITHDRAWN, Status.REJECTED)


@dataclass(frozen=True, slots=True)
class Lifecycle:
    endpoint_changes: Mapping[str, str]
    supersession_relations: frozenset[str]
    event_statuses: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EndpointChange:
    kind: str
    proposition: str
    new_kind: str | None = None
    into: str | None = None


def load_lifecycle(path: Path = RULES_PATH) -> Lifecycle:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["lifecycle"]
    changes = dict(raw["endpoint_changes"])
    if set(changes) != set(CHANGE_KINDS):
        raise ValueError(f"endpoint_changes는 {CHANGE_KINDS} 전부를 정해야 합니다")
    if unknown := set(changes.values()) - set(_REACTIONS):
        raise ValueError(f"알 수 없는 반응입니다: {sorted(unknown)}")
    return Lifecycle(
        changes, frozenset(raw["supersession_relations"]), tuple(raw["event_statuses"])
    )


class EdgeLedger:
    """사건을 추가만 합니다. 현재 상태는 매번 원장에서 계산합니다."""

    def __init__(self, lifecycle: Lifecycle, rules: RuleSet, kinds: Mapping[str, str]) -> None:
        self.events: list[EdgeEvent] = []
        self.blocked_reproposals = 0
        self._lifecycle = lifecycle
        self._rules = rules
        self._kinds = dict(kinds)
        self._revisions: dict[str, int] = {}
        self._rejected: set[tuple[EdgeKey, str]] = set()

    def states(self) -> dict[EdgeKey, EdgeState]:
        return project(self.events)

    def event_edges(self) -> list[EdgeKey]:
        """이벤트 계산이 읽을 수 있는 간선입니다(D3)."""
        statuses = self._lifecycle.event_statuses
        return [key for key, state in self.states().items() if state.status in statuses]

    def add_proposition(self, proposition: str, kind: str) -> None:
        self._kinds[proposition] = kind

    def assert_edge(self, key: EdgeKey, evidence: str = "", origin: EdgeKey | None = None) -> None:
        if (key, evidence) in self._rejected:
            self.blocked_reproposals += 1
            return
        if not self._rules.relation(key.relation).accepts(
            self._kinds[key.source], self._kinds[key.target]
        ):
            raise ValueError(f"끝점 표가 허용하지 않는 간선입니다: {key}")
        self._emit(EventType.ASSERTED, key, reason=evidence, origin=origin)
        if (
            key.relation in self._lifecycle.supersession_relations
            and self._kinds[key.target] == "DECISION"
        ):
            for other in self._touching(key.target):
                if other != key:
                    self._emit(EventType.FLAGGED, other, reason="SUPERSESSION")

    def change_endpoint(self, change: EndpointChange) -> None:
        self._revisions[change.proposition] = self._revision(change.proposition) + 1
        if change.new_kind is not None:
            self._kinds[change.proposition] = change.new_kind
        reaction = self._lifecycle.endpoint_changes[change.kind]
        for key in self._touching(change.proposition):
            self._react(reaction, key, change)

    def rejudge(self, key: EdgeKey, keep: bool) -> None:
        if self.states()[key].human is not None:
            self._emit(EventType.DIFF_FOR_REVIEW, key, reason="REJUDGE")
            return
        self._emit(EventType.REJUDGED, key, keep=keep)

    def withdraw(self, key: EdgeKey, evidence: str) -> None:
        if self.states()[key].human is not None:
            self._emit(EventType.DIFF_FOR_REVIEW, key, reason="WITHDRAW")
            return
        self._emit(EventType.WITHDRAWN, key, reason=evidence)

    def decide(self, key: EdgeKey, approve: bool, evidence: str = "") -> None:
        if approve:
            self._emit(EventType.APPROVED, key, actor="USER")
            return
        self._rejected.add((key, evidence))
        self._emit(EventType.REJECTED, key, actor="USER")

    def _react(self, reaction: str, key: EdgeKey, change: EndpointChange) -> None:
        if reaction == "keep":
            return
        if reaction == "rejudge":
            self._emit(EventType.FLAGGED, key, reason=change.kind)
        elif reaction == "invalidate":
            self._emit(EventType.INVALIDATED, key, reason=change.kind)
        elif reaction == "revalidate":
            fits = self._rules.relation(key.relation).accepts(
                self._kinds[key.source], self._kinds[key.target]
            )
            event = EventType.FLAGGED if fits else EventType.INVALIDATED
            self._emit(event, key, reason=f"{change.kind}:{'FITS' if fits else 'ENDPOINT_KIND'}")
        else:
            self._repoint(key, change)

    def _repoint(self, key: EdgeKey, change: EndpointChange) -> None:
        if change.into is None:
            raise ValueError("MERGE에는 into가 필요합니다")
        moved = EdgeKey(
            change.into if key.source == change.proposition else key.source,
            change.into if key.target == change.proposition else key.target,
            key.relation,
        )
        self._emit(EventType.INVALIDATED, key, reason="MERGED")
        if moved.source == moved.target:
            return
        if self.states().get(moved, None) is None or self.states()[moved].status in _CLOSED:
            self.assert_edge(moved, evidence="MERGED", origin=key)

    def _touching(self, proposition: str) -> list[EdgeKey]:
        return [
            key
            for key, state in self.states().items()
            if proposition in (key.source, key.target) and state.status not in _CLOSED
        ]

    def _revision(self, proposition: str) -> int:
        return self._revisions.get(proposition, 1)

    def _emit(
        self,
        type_: EventType,
        key: EdgeKey,
        *,
        actor: str = "AI",
        reason: str = "",
        keep: bool = True,
        origin: EdgeKey | None = None,
    ) -> None:
        self.events.append(
            EdgeEvent(
                type_,
                key,
                actor,
                reason,
                self._revision(key.source),
                self._revision(key.target),
                keep,
                origin,
            )
        )
