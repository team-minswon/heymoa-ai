"""합성 정답 간선에 변화를 주입해 생애주기 반응을 채점합니다(결정 D1~D5).

정답 반응은 yml이 아니라 결정문을 옮긴 `EXPECTED`가 갖습니다. yml로 채점하면 표가 틀려도 통과합니다.
"""

import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from benchmarks.relation.ledger import EdgeKey, EventType, Status
from benchmarks.relation.reactions import CHANGE_KINDS, EdgeLedger, EndpointChange, Lifecycle
from benchmarks.retrieval.relation import RelationNote
from benchmarks.retrieval.relation_rules import RuleSet

__all__ = ["EXPECTED", "run_scenarios"]

EXPECTED = {
    "AMEND": Status.ACTIVE,
    "REAFFIRM": Status.ACTIVE,
    "RESOLVE": Status.ACTIVE,
    "CORRECT": Status.FLAGGED,
    "USER_EDIT": Status.FLAGGED,
    "SUPERSEDED": Status.FLAGGED,
    "RETRACT": Status.INVALID,
    "DELETE": Status.INVALID,
}
"""2026-09-17 결정 D2의 표입니다. 종류 변경과 병합은 결과가 경우에 따라 갈려 따로 채점합니다."""

_KINDS = ("DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT")


@dataclass(frozen=True, slots=True)
class _World:
    lifecycle: Lifecycle
    rules: RuleSet
    note: RelationNote

    def kinds(self) -> dict[str, str]:
        kinds = {item.id: item.kind for item in self.note.propositions}
        kinds |= {query.id: query.kind for query in self.note.queries}
        return kinds

    def gold(self) -> list[EdgeKey]:
        return [
            EdgeKey(query.id, target, query.relation)
            for query in self.note.queries
            for target in sorted(query.targets)
        ]

    def ledger(self) -> EdgeLedger:
        ledger = EdgeLedger(self.lifecycle, self.rules, self.kinds())
        for edge in self.note.edges:
            ledger.assert_edge(EdgeKey(edge.source, edge.target, edge.kind), "seed")
        for key in self.gold():
            ledger.assert_edge(key, "gold")
        return ledger


def run_scenarios(
    lifecycle: Lifecycle, rules: RuleSet, notes: tuple[RelationNote, ...], seed: int = 7
) -> dict[str, Any]:
    worlds = [_World(lifecycle, rules, note) for note in notes if note.queries]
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
            for change in CHANGE_KINDS:
                rows += _one_change(world, key, side, proposition, change)
    return rows


def _one_change(
    world: _World, key: EdgeKey, side: str, proposition: str, change: str
) -> list[dict[str, Any]]:
    if change == "KIND_CHANGE":
        return [_kind_change(world, key, side, proposition, fits) for fits in (True, False)]
    if change == "MERGE":
        return [_merge(world, key, side, proposition)]
    ledger = world.ledger()
    ledger.change_endpoint(EndpointChange(change, proposition))
    status = ledger.states()[key].status
    return [_row(f"{change}", side, status is EXPECTED[change], status, ledger)]


def _kind_change(
    world: _World, key: EdgeKey, side: str, proposition: str, fits: bool
) -> dict[str, Any]:
    rule = world.rules.relation(key.relation)
    allowed = rule.sources if side == "source" else rule.targets
    current = world.kinds()[proposition]
    pool = [kind for kind in _KINDS if (kind in allowed) == fits and kind != current]
    if not pool:
        return _row(f"KIND_CHANGE:{'fits' if fits else 'breaks'}", side, True, None, None)
    ledger = world.ledger()
    ledger.change_endpoint(EndpointChange("KIND_CHANGE", proposition, new_kind=pool[0]))
    status = ledger.states()[key].status
    expected = Status.FLAGGED if fits else Status.INVALID
    return _row(
        f"KIND_CHANGE:{'fits' if fits else 'breaks'}", side, status is expected, status, ledger
    )


def _merge(world: _World, key: EdgeKey, side: str, proposition: str) -> dict[str, Any]:
    survivor = f"{proposition}#survivor"
    ledger = world.ledger()
    ledger.add_proposition(survivor, world.kinds()[proposition])
    ledger.change_endpoint(EndpointChange("MERGE", proposition, into=survivor))
    moved = EdgeKey(
        survivor if side == "source" else key.source,
        survivor if side == "target" else key.target,
        key.relation,
    )
    states = ledger.states()
    ok = states[key].status is Status.INVALID and states.get(moved) is not None
    ok = ok and states[moved].status is Status.ACTIVE
    return _row("MERGE", side, ok, states.get(moved, states[key]).status, ledger)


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
        ledger.decide(key, approve=False, evidence="gold")
        ledger.assert_edge(key, "gold")
        rows.append(
            _row(
                "D4:reproposal_blocked",
                "-",
                ledger.blocked_reproposals == 1,
                ledger.states()[key].status,
                ledger,
            )
        )
        ledger = world.ledger()
        ledger.withdraw(key, "utterance")
        rows.append(
            _row(
                "D5:withdraw",
                "-",
                ledger.states()[key].status is Status.WITHDRAWN,
                ledger.states()[key].status,
                ledger,
            )
        )
    return rows


def _after_approval(
    world: _World, key: EdgeKey, action: Callable[[EdgeLedger, EdgeKey], None], label: str
) -> dict[str, Any]:
    ledger = world.ledger()
    ledger.decide(key, approve=True)
    action(ledger, key)
    state = ledger.states()[key]
    ok = state.status is Status.ACTIVE and ledger.events[-1].type is EventType.DIFF_FOR_REVIEW
    return _row(label, "-", ok, state.status, ledger)


def _supersession_rows(world: _World) -> list[dict[str, Any]]:
    kinds = world.kinds()
    decisions = [key for key in world.gold() if kinds[key.target] == "DECISION"]
    rows = []
    for key in decisions:
        challenger = f"{key.target}#challenge"
        ledger = world.ledger()
        ledger.add_proposition(challenger, "INSIGHT")
        ledger.assert_edge(EdgeKey(challenger, key.target, "CHALLENGES"), "new")
        status = ledger.states()[key].status
        rows.append(
            _row("D2:supersession_flag", "target", status is Status.FLAGGED, status, ledger)
        )
    return rows


def _row(
    scenario: str, side: str, ok: bool, status: Status | None, ledger: EdgeLedger | None
) -> dict[str, Any]:
    flagged = (
        0 if ledger is None else sum(event.type is EventType.FLAGGED for event in ledger.events)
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
                if old is None or old.human is None or state.status is old.status:
                    continue
                by_human = last is not None and last.actor == "USER" and last.key == key
                by_endpoint = state.status in (Status.FLAGGED, Status.INVALID)
                if not by_human and not by_endpoint:
                    violations["D4_ai_overwrote_human"] += 1
            used = set(ledger.event_edges())
            violations["D3_event_used_non_active"] += sum(
                after[key].status is not Status.ACTIVE for key in used
            )
    return {"walks": walks, "steps": steps, "violations": dict(violations)}


def _random_step(
    rng: random.Random, ledger: EdgeLedger, propositions: list[str], world: _World
) -> None:
    states = ledger.states()
    keys = sorted(states, key=lambda key: (key.source, key.target, key.relation))
    action = rng.choice(("change", "change", "rejudge", "withdraw", "approve", "reject"))
    if action == "change" or not keys:
        change = rng.choice([kind for kind in CHANGE_KINDS if kind not in ("KIND_CHANGE", "MERGE")])
        ledger.change_endpoint(EndpointChange(change, rng.choice(propositions)))
        return
    key = rng.choice(keys)
    if action == "rejudge":
        ledger.rejudge(key, keep=rng.random() < 0.5)
    elif action == "withdraw":
        ledger.withdraw(key, "utterance")
    else:
        ledger.decide(key, approve=action == "approve")
