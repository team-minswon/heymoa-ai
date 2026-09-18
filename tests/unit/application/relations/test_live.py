from heymoa.application.dto.live import LiveSnapshot, Proposal, Utterance
from heymoa.application.dto.live.change import Change
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies

_POLICY = load_policies().relations
_NOTE = parse_tsid("0K9GVJT2C4Q2A")


def _proposal(number: int, created: int, **overrides: object) -> Proposal:
    values: dict[str, object] = {
        "id": Tsid(number),
        "revision": 1,
        "kind": ProposalKind.DECISION,
        "content": f"명제 {number}",
        "closed": False,
        "created_sequence": created,
        "last_evidence_sequence": created,
    }
    values.update(overrides)
    return Proposal(**values)  # type: ignore[arg-type]


def _snapshot(*proposals: Proposal, from_sequence: int = 5) -> LiveSnapshot:
    batch = tuple(
        Utterance(Tsid(100 + sequence), sequence, "전사", None)
        for sequence in range(from_sequence, from_sequence + 2)
    )
    return LiveSnapshot(
        note_id=_NOTE,
        meeting_ended=False,
        max_sequence=from_sequence + 1,
        boundary_sequence=None,
        from_sequence=from_sequence,
        to_sequence=from_sequence + 1,
        context_from_sequence=None,
        window=(),
        batch=batch,
        proposals=proposals,
    )


def test_직전_배치가_세운_명제가_이번_도착입니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 3))
    cycle = build_relation_cycle(snapshot, 5, (), _POLICY)
    assert cycle is not None
    assert {arrival.proposition for arrival in cycle.arrivals} == {
        Tsid(2).to_string(),
        Tsid(3).to_string(),
    }


def test_같은_배치의_명제끼리_서로_후보가_됩니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 3))
    cycle = build_relation_cycle(snapshot, 5, (), _POLICY)
    assert cycle is not None
    assert cycle.arrivals[0].scope.cycle_group == (Tsid(2).to_string(), Tsid(3).to_string())


def test_닫힌_명제는_도착도_후보도_아닙니다() -> None:
    snapshot = _snapshot(_proposal(1, 3, closed=True), _proposal(2, 1))
    cycle = build_relation_cycle(snapshot, 5, (), _POLICY)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(2).to_string()]


def test_도착도_끝점_변화도_없으면_관계_단계를_부르지_않습니다() -> None:
    assert build_relation_cycle(_snapshot(), 5, (), _POLICY) is None


def test_끝점_변화만_있어도_cycle을_냅니다() -> None:
    target = _proposal(1, 5)
    change = Change(1, Operation.CORRECT, target, None, "고칩니다", ())
    cycle = build_relation_cycle(_snapshot(target), 5, (change,), _POLICY)
    assert cycle is not None
    assert (cycle.arrivals, len(cycle.changes)) == ((), 1)
