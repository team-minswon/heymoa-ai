"""합성 정답 간선에 변화를 주입해 생애주기 반응을 채점합니다(결정 D1~D5).

정답 반응은 yml이 아니라 결정문을 옮긴 `EXPECTED`가 갖습니다. yml로 채점하면 표가 틀려도 통과합니다.
"""

import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from benchmarks.relation.reactions import EdgeLedger, view_status
from benchmarks.retrieval.relation import RelationNote
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.relations.lifecycle import ObservedChange
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    EndpointChange,
    RelationEdge,
    RelationEventType,
)

__all__ = ["EXPECTED", "run_scenarios"]

EXPECTED = {
    EndpointChange.AMEND: "ACTIVE",
    EndpointChange.REAFFIRM: "ACTIVE",
    EndpointChange.RESOLVE: "ACTIVE",
    EndpointChange.CORRECT: "FLAGGED",
    EndpointChange.USER_EDIT: "FLAGGED",
    EndpointChange.SUPERSEDED: "FLAGGED",
    EndpointChange.RETRACT: "INVALID",
    EndpointChange.DELETE: "INVALID",
}
"""2026-09-17 결정 D2의 표입니다. 종류 변경과 병합은 결과가 경우에 따라 갈려 따로 채점합니다."""

_KINDS = ("DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT")


@dataclass(frozen=True, slots=True)
class _World:
    policy: RelationPolicy
    note: RelationNote

    def kinds(self) -> dict[str, str]:
        kinds = {item.id: item.kind for item in self.note.propositions}
        kinds |= {query.id: query.kind for query in self.note.queries}
        return kinds

    def gold(self) -> list[RelationEdge]:
        return [
            RelationEdge(query.id, target, query.relation)
            for query in self.note.queries
            for target in sorted(query.targets)
        ]

    def ledger(self) -> EdgeLedger:
        ledger = EdgeLedger(self.policy, self.kinds())
        for edge in self.note.edges:
            ledger.assert_edge(RelationEdge(edge.source, edge.target, edge.kind), "seed")
        for key in self.gold():
            ledger.assert_edge(key, "gold")
        return ledger


def run_scenarios(
    policy: RelationPolicy, notes: tuple[RelationNote, ...], seed: int = 7
) -> dict[str, Any]:
    worlds = [_World(policy, note) for note in notes if note.queries]
    rows = [row for world in worlds for row in _endpoint_rows(world)]
    rows += [row for world in worlds for row in _human_rows(world)]
    rows += [row for world in worlds for row in _supersession_rows(world)]
    return {
        "accuracy": _accuracy(rows),
        "failures": [row for row in rows if not row["ok"]][:20],
        "invariants": _random_walks(worlds, seed),
    }


def _endpoint_rows(world: _World) -> list[dict[str, Any]]:
    rows = []
    for key in world.gold():
        for side in ("source", "target"):
            proposition = getattr(key, side)
            for change in EndpointChange:
                rows += _one_change(world, key, side, proposition, change)
    return rows


def _one_change(
    world: _World, key: RelationEdge, side: str, proposition: str, change: EndpointChange
) -> list[dict[str, Any]]:
    if change is EndpointChange.KIND_CHANGE:
        return [_kind_change(world, key, side, proposition, fits) for fits in (True, False)]
    if change is EndpointChange.MERGE:
        return [_merge(world, key, side, proposition)]
    ledger = world.ledger()
    ledger.change_endpoint(ObservedChange(proposition, change))
    status = view_status(ledger.states()[key])
    return [_row(change.value, side, status == EXPECTED[change], status, ledger)]


def _kind_change(
    world: _World, key: RelationEdge, side: str, proposition: str, fits: bool
) -> dict[str, Any]:
    rule = world.policy.rule(key.kind)
    allowed = rule.sources if side == "source" else rule.targets
    current = world.kinds()[proposition]
    pool = [kind for kind in _KINDS if (kind in allowed) == fits and kind != current]
    if not pool:
        return _row(f"KIND_CHANGE:{'fits' if fits else 'breaks'}", side, True, None, None)
    ledger = world.ledger()
    ledger.change_endpoint(ObservedChange(proposition, EndpointChange.KIND_CHANGE), pool[0])
    status = view_status(ledger.states()[key])
    expected = "FLAGGED" if fits else "INVALID"
    return _row(
        f"KIND_CHANGE:{'fits' if fits else 'breaks'}", side, status == expected, status, ledger
    )


def _merge(world: _World, key: RelationEdge, side: str, proposition: str) -> dict[str, Any]:
    survivor = f"{proposition}#survivor"
    ledger = world.ledger()
    ledger.add_proposition(survivor, world.kinds()[proposition])
    ledger.change_endpoint(ObservedChange(proposition, EndpointChange.MERGE, survivor))
    moved = RelationEdge(
        survivor if side == "source" else key.source,
        survivor if side == "target" else key.target,
        key.kind,
    )
    states = ledger.states()
    ok = view_status(states[key]) == "INVALID" and states.get(moved) is not None
    ok = ok and view_status(states[moved]) == "ACTIVE"
    return _row("MERGE", side, ok, view_status(states.get(moved, states[key])), ledger)


def _human_rows(world: _World) -> list[dict[str, Any]]:
    rows = []
    for key in world.gold():
        rows.append(
            _after_approval(
                world, key, lambda ledger, k: ledger.rejudge(k, keep=False), "D4:rejudge"
            )
        )
        rows.append(
            _after_approval(
                world, key, lambda ledger, k: ledger.withdraw(k, "utterance"), "D4:withdraw"
            )
        )
        ledger = world.ledger()
        ledger.decide(key, approve=False)
        ledger.assert_edge(key, "gold")
        rows.append(
            _row(
                "D4:reproposal_blocked",
                "-",
                ledger.blocked_reproposals == 1,
                view_status(ledger.states()[key]),
                ledger,
            )
        )
        ledger = world.ledger()
        ledger.withdraw(key, "utterance")
        status = view_status(ledger.states()[key])
        rows.append(_row("D5:withdraw", "-", status == "WITHDRAWN", status, ledger))
    return rows


def _after_approval(
    world: _World, key: RelationEdge, action: Callable[[EdgeLedger, RelationEdge], None], label: str
) -> dict[str, Any]:
    ledger = world.ledger()
    ledger.decide(key, approve=True)
    action(ledger, key)
    status = view_status(ledger.states()[key])
    diff = ledger.events[-1].type is RelationEventType.DIFF_FOR_REVIEW
    return _row(label, "-", status == "ACTIVE" and diff, status, ledger)


def _supersession_rows(world: _World) -> list[dict[str, Any]]:
    kinds = world.kinds()
    decisions = [key for key in world.gold() if kinds[key.target] == "DECISION"]
    rows = []
    for key in decisions:
        challenger = f"{key.target}#challenge"
        ledger = world.ledger()
        ledger.add_proposition(challenger, "INSIGHT")
        ledger.assert_edge(RelationEdge(challenger, key.target, "CHALLENGES"), "new")
        status = view_status(ledger.states()[key])
        rows.append(_row("D2:supersession_flag", "target", status == "FLAGGED", status, ledger))
    return rows


def _row(
    scenario: str, side: str, ok: bool, status: str | None, ledger: EdgeLedger | None
) -> dict[str, Any]:
    flagged = (
        0
        if ledger is None
        else sum(event.type is RelationEventType.FLAGGED for event in ledger.events)
    )
    return {
        "scenario": scenario,
        "side": side,
        "ok": ok,
        "status": str(status),
        "flag_events": flagged,
    }


def _accuracy(rows: list[dict[str, Any]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for scenario in sorted({row["scenario"] for row in rows}):
        group = [row for row in rows if row["scenario"] == scenario]
        output[scenario] = {
            "cases": len(group),
            "correct": sum(row["ok"] for row in group) / len(group),
            "flag_events_mean": sum(row["flag_events"] for row in group) / len(group),
        }
    return output


def _random_walks(
    worlds: list[_World], seed: int, walks: int = 200, steps: int = 25
) -> dict[str, Any]:
    """무작위 조작 순서에서도 깨지면 안 되는 불변식을 셉니다."""
    rng = random.Random(seed)  # noqa: S311 - 재현 가능한 시뮬레이션 순서입니다
    violations: Counter[str] = Counter()
    for _ in range(walks):
        world = rng.choice(worlds)
        ledger = world.ledger()
        propositions = sorted(world.kinds())
        for _ in range(steps):
            before = ledger.states()
            _random_step(rng, ledger, propositions, world)
            after = ledger.states()
            last = ledger.events[-1] if ledger.events else None
            for key, state in after.items():
                old = before.get(key)
                if old is None or not old.human_decided or view_status(state) == view_status(old):
                    continue
                by_human = last is not None and last.actor is Actor.USER and last.edge == key
                by_endpoint = view_status(state) in ("FLAGGED", "INVALID")
                if not by_human and not by_endpoint:
                    violations["D4_ai_overwrote_human"] += 1
            violations["D3_event_used_non_active"] += sum(
                view_status(after[key]) != "ACTIVE" for key in ledger.readable_edges()
            )
    return {"walks": walks, "steps": steps, "violations": dict(violations)}


def _random_step(
    rng: random.Random, ledger: EdgeLedger, propositions: list[str], world: _World
) -> None:
    states = ledger.states()
    keys = sorted(states, key=lambda key: (key.source, key.target, key.kind))
    action = rng.choice(("change", "change", "rejudge", "withdraw", "approve", "reject"))
    if action == "change" or not keys:
        change = rng.choice(list(EXPECTED))
        ledger.change_endpoint(ObservedChange(rng.choice(propositions), change))
        return
    key = rng.choice(keys)
    if action == "rejudge":
        ledger.rejudge(key, keep=rng.random() < 0.5)
    elif action == "withdraw":
        ledger.withdraw(key, "utterance")
    else:
        ledger.decide(key, approve=action == "approve")
