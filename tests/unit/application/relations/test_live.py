from dataclasses import replace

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


def test_판정받지_않은_명제는_생긴_구간과_관계없이_전부_도착입니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    cycle = build_relation_cycle(snapshot, frozenset(), (), _POLICY)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [
        Tsid(1).to_string(),
        Tsid(2).to_string(),
        Tsid(3).to_string(),
    ]


def test_판정받은_명제는_도착이_아닙니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3))
    cycle = build_relation_cycle(snapshot, frozenset({Tsid(1).to_string()}), (), _POLICY)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(2).to_string()]


def test_같은_cycle의_도착끼리_서로_후보가_됩니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    cycle = build_relation_cycle(snapshot, frozenset({Tsid(1).to_string()}), (), _POLICY)
    assert cycle is not None
    assert cycle.arrivals[0].scope.cycle_group == (Tsid(2).to_string(), Tsid(3).to_string())


def test_도착은_상한까지_먼저_생긴_것부터_묻습니다() -> None:
    snapshot = _snapshot(_proposal(2, 4), _proposal(1, 1))
    policy = _POLICY.model_copy(update={"max_arrivals": 1})
    cycle = build_relation_cycle(snapshot, frozenset(), (), policy)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(1).to_string()]


def test_닫힌_명제는_도착도_후보도_아닙니다() -> None:
    snapshot = _snapshot(_proposal(1, 3, closed=True), _proposal(2, 1))
    cycle = build_relation_cycle(snapshot, frozenset(), (), _POLICY)
    assert cycle is not None
    assert [arrival.proposition for arrival in cycle.arrivals] == [Tsid(2).to_string()]


def test_도착도_끝점_변화도_없으면_관계_단계를_부르지_않습니다() -> None:
    assert build_relation_cycle(_snapshot(), frozenset(), (), _POLICY) is None


def test_도착_상한에_밀린_명제_수를_싣습니다() -> None:
    snapshot = _snapshot(_proposal(1, 1), _proposal(2, 3), _proposal(3, 4))
    policy = _POLICY.model_copy(update={"max_arrivals": 1})
    cycle = build_relation_cycle(snapshot, frozenset(), (), policy)
    assert cycle is not None
    assert cycle.deferred == 2


def test_모두_판정받았고_끝점_변화도_없으면_관계_단계를_부르지_않습니다() -> None:
    snapshot = _snapshot(_proposal(1, 1))
    assert build_relation_cycle(snapshot, frozenset({Tsid(1).to_string()}), (), _POLICY) is None


def test_끝점_변화만_있어도_cycle을_냅니다() -> None:
    target = _proposal(1, 5)
    change = Change(1, Operation.CORRECT, target, None, "고칩니다", ())
    cycle = build_relation_cycle(
        _snapshot(target), frozenset({target.id.to_string()}), (change,), _POLICY
    )
    assert cycle is not None
    assert (cycle.arrivals, len(cycle.changes)) == ((), 1)


def test_도착에_가장_늦은_근거_발화의_원문을_싣습니다() -> None:
    evidence = Utterance(Tsid(200), 3, "캐시를 바꾸기로 했습니다", None)
    snapshot = replace(_snapshot(_proposal(1, 3)), window=(evidence,))
    cycle = build_relation_cycle(snapshot, frozenset(), (), _POLICY)
    assert cycle is not None
    assert cycle.arrivals[0].utterance == "캐시를 바꾸기로 했습니다"


def test_근거_발화가_스냅숏에_없으면_원문을_비웁니다() -> None:
    cycle = build_relation_cycle(_snapshot(_proposal(1, 3)), frozenset(), (), _POLICY)
    assert cycle is not None
    assert cycle.arrivals[0].utterance == ""
