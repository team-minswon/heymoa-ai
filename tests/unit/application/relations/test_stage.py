from collections.abc import Mapping, Sequence

import pytest

from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationJudge,
    RelationJudgeError,
    RelationLedger,
    RelationLedgerConflictError,
)
from heymoa.application.services.relations.candidates import CandidateScope
from heymoa.application.services.relations.lifecycle import ObservedChange
from heymoa.application.services.relations.stage import (
    RelationArrival,
    RelationCycle,
    RelationStage,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    EndpointChange,
    RelationEdge,
    RelationEvent,
    RelationEventType,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgressRepository

_NOTE = Tsid(1)
_KINDS = {
    "insight": ProposalKind.INSIGHT,
    "decision": ProposalKind.DECISION,
    "action": ProposalKind.ACTION_ITEM,
    "other": ProposalKind.DECISION,
}
_CONTENTS = {
    "insight": "캐시가 느립니다",
    "decision": "캐시를 바꿉니다",
    "action": "캐시 교체",
    "other": "캐시를 유지합니다",
}
_SUPPORTS = RelationEdge("insight", "decision", "SUPPORTS")


class _Ledger(RelationLedger):
    def __init__(self, events: Sequence[RelationEvent] = ()) -> None:
        self.events = list(events)
        self.appends = 0

    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        return tuple(self.events)

    async def append_events(
        self, note_id: Tsid, expected_length: int, events: Sequence[RelationEvent]
    ) -> None:
        if expected_length != len(self.events):
            raise RelationLedgerConflictError
        self.appends += 1
        self.events += events


class _Judge(RelationJudge):
    def __init__(self, answers: Mapping[str, Sequence[int]] | Exception) -> None:
        self._answers = answers
        self.queries: list[RelationQuery] = []

    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        self.queries.append(query)
        if isinstance(self._answers, Exception):
            raise self._answers
        return self._answers


def _arrival(proposition: str = "insight", cycle: Sequence[str] = ("decision",)) -> RelationArrival:
    return RelationArrival(
        proposition, _CONTENTS[proposition], "발화", "u1", CandidateScope(cycle, (), ())
    )


def _cycle(
    arrivals: Sequence[RelationArrival] = (), changes: Sequence[ObservedChange] = ()
) -> RelationCycle:
    return RelationCycle(_NOTE, arrivals, changes, _KINDS, dict.fromkeys(_KINDS, 1), _CONTENTS)


async def _run(
    ledger: _Ledger,
    judge: _Judge,
    cycle: RelationCycle,
    arrivals: FakeLiveProgressRepository | None = None,
) -> dict[RelationEdge, RelationStatus]:
    stage = RelationStage(
        ledger, arrivals or FakeLiveProgressRepository(), judge, load_policies().relations
    )
    await stage.run(cycle)
    return {edge: state.status for edge, state in fold_relation_events(ledger.events).items()}


async def test_답한_관계를_제안으로_이력에_덧붙입니다() -> None:
    ledger = _Ledger()
    states = await _run(ledger, _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))
    assert states == {_SUPPORTS: RelationStatus.PROPOSED}


async def test_후보가_없으면_판정을_부르지_않습니다() -> None:
    judge = _Judge({})
    await _run(_Ledger(), judge, _cycle([_arrival(cycle=())]))
    assert judge.queries == []


async def test_덧붙일_사건이_없으면_이력에_쓰지_않습니다() -> None:
    ledger = _Ledger()
    await _run(ledger, _Judge({"SUPPORTS": []}), _cycle([_arrival()]))
    assert ledger.appends == 0


async def test_겹침을_못_정한_관계는_재확인으로_보냅니다() -> None:
    ledger = _Ledger()
    await _run(ledger, _Judge({"SUPPORTS": [1], "CHALLENGES": [1]}), _cycle([_arrival()]))
    flagged = fold_relation_events(ledger.events)
    assert all(state.needs_recheck for state in flagged.values()) and len(flagged) == 2


async def test_사람이_기각한_관계는_같은_근거로_다시_제안하지_않습니다() -> None:
    history = [
        RelationEvent(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u1"),
        RelationEvent(RelationEventType.REJECTED, _SUPPORTS, Actor.USER, 1, 1),
    ]
    states = await _run(_Ledger(history), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))
    assert states == {_SUPPORTS: RelationStatus.REJECTED}


async def test_판정이_실패하면_끝점_반응도_쓰지_않습니다() -> None:
    other = RelationEdge("action", "decision", "IMPLEMENTS")
    history = [RelationEvent(RelationEventType.ASSERTED, other, Actor.AI, 1, 1, "u0")]
    ledger = _Ledger(history)
    cycle = _cycle([_arrival()], [ObservedChange("decision", EndpointChange.CORRECT)])
    with pytest.raises(RelationJudgeError):
        await _run(ledger, _Judge(RelationJudgeError("모양")), cycle)
    assert ledger.appends == 0


async def test_끝점_변화에_반응한_뒤_새_관계를_제안합니다() -> None:
    history = [RelationEvent(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")]
    ledger = _Ledger(history)
    cycle = _cycle([_arrival("action")], [ObservedChange("insight", EndpointChange.DELETE)])
    states = await _run(ledger, _Judge({"IMPLEMENTS": [1]}), cycle)
    assert states == {
        _SUPPORTS: RelationStatus.INVALID,
        RelationEdge("action", "decision", "IMPLEMENTS"): RelationStatus.PROPOSED,
    }


async def test_같은_cycle에_삭제된_명제에는_새_관계를_붙이지_않습니다() -> None:
    judge = _Judge({"IMPLEMENTS": [1]})
    cycle = _cycle([_arrival("action")], [ObservedChange("decision", EndpointChange.DELETE)])
    await _run(_Ledger(), judge, cycle)
    assert judge.queries == []


async def test_읽은_뒤_이력이_늘었으면_쓰지_않습니다() -> None:
    class _Racing(_Ledger):
        async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
            loaded = await super().load_events(note_id)
            self.events.append(
                RelationEvent(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "race")
            )
            return loaded

    with pytest.raises(RelationLedgerConflictError):
        await _run(_Racing(), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))


def test_판이_빠진_명제가_있으면_cycle을_만들_수_없습니다() -> None:
    with pytest.raises(ValueError, match="판"):
        RelationCycle(_NOTE, (), (), _KINDS, {}, _CONTENTS)


async def test_이미_물어본_명제는_다시_묻지_않습니다() -> None:
    history = [RelationEvent(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")]
    judge = _Judge({"SUPPORTS": [1]})
    await _run(_Ledger(history), judge, _cycle([_arrival()]))
    assert judge.queries == []


async def test_관계_없음으로_끝난_도착도_판정받은_것으로_남깁니다() -> None:
    arrivals = FakeLiveProgressRepository()
    await _run(_Ledger(), _Judge({"SUPPORTS": []}), _cycle([_arrival()]), arrivals)
    assert await arrivals.load_judged_propositions(_NOTE) == frozenset({"insight"})


async def test_이력에_못_쓰면_판정받은_것으로_남기지_않습니다() -> None:
    arrivals = FakeLiveProgressRepository()
    ledger = _Ledger()
    ledger.events.append(RelationEvent(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0"))

    class _Stale(_Ledger):
        async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
            return ()

    with pytest.raises(RelationLedgerConflictError):
        await _run(_Stale(ledger.events), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]), arrivals)
    assert await arrivals.load_judged_propositions(_NOTE) == frozenset()
