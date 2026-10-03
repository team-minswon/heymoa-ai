from collections.abc import Mapping, Sequence

import anyio
import pytest

from heymoa.application.dto.relations import RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationJudge,
    RelationJudgeError,
    RelationLedgerConflictError,
)
from heymoa.application.services.relations.candidates import CandidateScope
from heymoa.application.services.relations.lifecycle import ObservedChange
from heymoa.application.services.relations.stage import (
    RelationArrival,
    RelationCycle,
    RelationCycleOutcome,
    RelationStage,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    EndpointChange,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgresses
from tests.doubles.ports import SnapshotShortlistIndex
from tests.doubles.relations import FakeRelationLedger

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
_SUPPORTS = RelationEdgeVo("insight", "decision", "SUPPORTS")


class _Judge(RelationJudge):
    def __init__(self, answers: Mapping[str, Sequence[int]] | Exception) -> None:
        self._answers = answers
        self.queries: list[RelationQueryDto] = []

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        self.queries.append(query)
        if isinstance(self._answers, Exception):
            raise self._answers
        return self._answers


class _BrokenOn(_Judge):
    """한 명제에서만 판정자가 실패하거나 끝나지 않습니다."""

    def __init__(self, answers: Mapping[str, Sequence[int]], broken: str, *, hang: bool) -> None:
        super().__init__(answers)
        self._broken = _CONTENTS[broken]
        self._hang = hang

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        if query.content == self._broken:
            if self._hang:
                await anyio.sleep_forever()
            raise RelationJudgeError("장애")
        return await super().judge_relations(query)


def _arrival(proposition: str = "insight", cycle: Sequence[str] = ("decision",)) -> RelationArrival:
    return RelationArrival(
        proposition, _CONTENTS[proposition], "발화", "u1", CandidateScope(cycle, (), ())
    )


def _cycle(
    arrivals: Sequence[RelationArrival] = (), changes: Sequence[ObservedChange] = ()
) -> RelationCycle:
    return RelationCycle(_NOTE, arrivals, changes, _KINDS, dict.fromkeys(_KINDS, 1), _CONTENTS)


async def _outcome(
    ledger: FakeRelationLedger,
    judge: _Judge,
    cycle: RelationCycle,
    arrivals: FakeLiveProgresses | None = None,
    *,
    judging_seconds: float = 5.0,
) -> RelationCycleOutcome:
    stage = RelationStage(
        ledger,
        arrivals or FakeLiveProgresses(),
        judge,
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    return await _finish(stage, cycle, judging_seconds)


async def _finish(
    stage: RelationStage, cycle: RelationCycle, seconds: float
) -> RelationCycleOutcome:
    """관계 흐름 그래프가 잇는 순서를 차례로 돌립니다. 판정은 도착마다 따로입니다."""
    round_ = await stage.begin_round(cycle)
    judged = [
        await stage.ask_arrival(round_, arrival, seconds=seconds) for arrival in cycle.arrivals
    ]
    return await stage.finish_round(round_, judged)


async def _run(
    ledger: FakeRelationLedger,
    judge: _Judge,
    cycle: RelationCycle,
    arrivals: FakeLiveProgresses | None = None,
    *,
    judging_seconds: float = 5.0,
) -> dict[RelationEdgeVo, RelationStatus]:
    await _outcome(ledger, judge, cycle, arrivals, judging_seconds=judging_seconds)
    return {edge: state.status for edge, state in fold_relation_events(ledger.events).items()}


async def test_답한_관계를_제안으로_이력에_덧붙입니다() -> None:
    ledger = FakeRelationLedger()
    states = await _run(ledger, _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))
    assert states == {_SUPPORTS: RelationStatus.PROPOSED}


async def test_후보가_없으면_판정을_부르지_않습니다() -> None:
    judge = _Judge({})
    await _run(FakeRelationLedger(), judge, _cycle([_arrival(cycle=())]))
    assert judge.queries == []


async def test_덧붙일_사건이_없으면_이력에_쓰지_않습니다() -> None:
    ledger = FakeRelationLedger()
    await _run(ledger, _Judge({"SUPPORTS": []}), _cycle([_arrival()]))
    assert ledger.appends == 0


async def test_겹침을_못_정한_관계는_재확인으로_보냅니다() -> None:
    ledger = FakeRelationLedger()
    await _run(ledger, _Judge({"SUPPORTS": [1], "CHALLENGES": [1]}), _cycle([_arrival()]))
    flagged = fold_relation_events(ledger.events)
    assert all(state.needs_recheck for state in flagged.values()) and len(flagged) == 2


async def test_사람이_기각한_관계는_같은_근거로_다시_제안하지_않습니다() -> None:
    history = [
        RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u1"),
        RelationEventVo(RelationEventType.REJECTED, _SUPPORTS, Actor.USER, 1, 1),
    ]
    states = await _run(
        FakeRelationLedger(history), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()])
    )
    assert states == {_SUPPORTS: RelationStatus.REJECTED}


async def test_판정이_실패해도_끝점_반응은_씁니다() -> None:
    other = RelationEdgeVo("action", "decision", "IMPLEMENTS")
    history = [RelationEventVo(RelationEventType.ASSERTED, other, Actor.AI, 1, 1, "u0")]
    ledger = FakeRelationLedger(history)
    cycle = _cycle([_arrival()], [ObservedChange("decision", EndpointChange.DELETE)])
    states = await _run(ledger, _Judge(RelationJudgeError("모양")), cycle)
    assert states == {other: RelationStatus.INVALID}


async def test_끝점_변화에_반응한_뒤_새_관계를_제안합니다() -> None:
    history = [RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")]
    ledger = FakeRelationLedger(history)
    cycle = _cycle([_arrival("action")], [ObservedChange("insight", EndpointChange.DELETE)])
    states = await _run(ledger, _Judge({"IMPLEMENTS": [1]}), cycle)
    assert states == {
        _SUPPORTS: RelationStatus.INVALID,
        RelationEdgeVo("action", "decision", "IMPLEMENTS"): RelationStatus.PROPOSED,
    }


async def test_같은_cycle에_삭제된_명제에는_새_관계를_붙이지_않습니다() -> None:
    judge = _Judge({"IMPLEMENTS": [1]})
    cycle = _cycle([_arrival("action")], [ObservedChange("decision", EndpointChange.DELETE)])
    await _run(FakeRelationLedger(), judge, cycle)
    assert judge.queries == []


async def test_다시_읽은_뒤에도_이력이_늘었으면_쓰지_않습니다() -> None:
    other = RelationEdgeVo("other", "decision", "SUPPORTS")

    class _Racing(FakeRelationLedger):
        async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
            loaded = await super().find_all_by_note_id(note_id)
            self.events.append(
                RelationEventVo(RelationEventType.ASSERTED, other, Actor.AI, 1, 1, "race")
            )
            return loaded

    with pytest.raises(RelationLedgerConflictError):
        await _run(_Racing(), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))


async def test_읽은_뒤_이력이_한_번_늘었으면_다시_읽어_덧붙이고_다시_묻지_않습니다() -> None:
    """다른 흐름이 먼저 덧붙여도 판정을 버리지 않습니다. 버리면 같은 도착을 다음 흐름이 또 묻습니다."""

    class _RacedOnce(FakeRelationLedger):
        async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
            loaded = await super().find_all_by_note_id(note_id)
            if not self.events:
                other = RelationEdgeVo("other", "decision", "SUPPORTS")
                self.events.append(
                    RelationEventVo(RelationEventType.ASSERTED, other, Actor.AI, 1, 1, "race")
                )
            return loaded

    arrivals = FakeLiveProgresses()
    await _run(_RacedOnce(), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]), arrivals)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset({"insight"})


async def test_충돌_뒤_다시_읽은_이력에_같은_반응이_있으면_다시_쓰지_않습니다() -> None:
    """다른 흐름이 같은 끝점 변화에 먼저 반응했으면, 재시도는 그 반응을 한 번 더 덧붙이지 않습니다."""
    asserted = RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")
    flagged = RelationEventVo(RelationEventType.FLAGGED, _SUPPORTS, Actor.AI, 1, 1, "CORRECT")

    class _ReactedOnce(FakeRelationLedger):
        async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
            loaded = await super().find_all_by_note_id(note_id)
            if flagged not in self.events:
                self.events.append(flagged)
            return loaded

    ledger = _ReactedOnce([asserted])
    cycle = _cycle(changes=[ObservedChange("decision", EndpointChange.CORRECT)])
    await _run(ledger, _Judge({}), cycle)
    assert ledger.events == [asserted, flagged]


def test_판이_빠진_명제가_있으면_cycle을_만들_수_없습니다() -> None:
    with pytest.raises(ValueError, match="판"):
        RelationCycle(_NOTE, (), (), _KINDS, {}, _CONTENTS)


async def test_이미_물어본_명제는_다시_묻지_않습니다() -> None:
    history = [RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")]
    judge = _Judge({"SUPPORTS": [1]})
    await _run(FakeRelationLedger(history), judge, _cycle([_arrival()]))
    assert judge.queries == []


async def test_관계_없음으로_끝난_도착도_판정받은_것으로_남깁니다() -> None:
    arrivals = FakeLiveProgresses()
    await _run(FakeRelationLedger(), _Judge({"SUPPORTS": []}), _cycle([_arrival()]), arrivals)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset({"insight"})


async def test_이력에_못_쓰면_판정받은_것으로_남기지_않습니다() -> None:
    arrivals = FakeLiveProgresses()
    ledger = FakeRelationLedger()
    ledger.events.append(
        RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")
    )

    class _Stale(FakeRelationLedger):
        async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
            return ()

    with pytest.raises(RelationLedgerConflictError):
        await _run(_Stale(ledger.events), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]), arrivals)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset()


_TWO_ARRIVALS = (_arrival("action"), _arrival("insight"))
_BOTH_ANSWERS = {"IMPLEMENTS": [1], "SUPPORTS": [1]}


async def test_도착_하나가_판정에_실패해도_다른_도착의_관계는_남습니다() -> None:
    judge = _BrokenOn(_BOTH_ANSWERS, "action", hang=False)
    states = await _run(FakeRelationLedger(), judge, _cycle(_TWO_ARRIVALS))
    assert states == {_SUPPORTS: RelationStatus.PROPOSED}


async def test_판정에_실패한_도착은_관계_없음으로_닫습니다() -> None:
    arrivals = FakeLiveProgresses()
    judge = _BrokenOn(_BOTH_ANSWERS, "action", hang=False)
    await _run(FakeRelationLedger(), judge, _cycle(_TWO_ARRIVALS), arrivals)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset({"action", "insight"})


async def test_판정에_실패한_도착_수를_결과에_남깁니다() -> None:
    judge = _BrokenOn(_BOTH_ANSWERS, "action", hang=False)
    outcome = await _outcome(FakeRelationLedger(), judge, _cycle(_TWO_ARRIVALS))
    assert (outcome.counts.judged, outcome.counts.failed) == (2, 1)


async def test_판정_상한을_넘긴_도착은_관계_없음으로_닫습니다() -> None:
    """재시도 장치가 없습니다. 다시 묻지 않고 사유만 지표에 남깁니다."""
    arrivals = FakeLiveProgresses()
    judge = _BrokenOn(_BOTH_ANSWERS, "insight", hang=True)
    await _run(FakeRelationLedger(), judge, _cycle(_TWO_ARRIVALS), arrivals, judging_seconds=0.05)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset({"action", "insight"})


async def test_판정_상한을_넘긴_도착의_사유를_결과에_남깁니다() -> None:
    judge = _BrokenOn(_BOTH_ANSWERS, "insight", hang=True)
    outcome = await _outcome(
        FakeRelationLedger(), judge, _cycle(_TWO_ARRIVALS), judging_seconds=0.05
    )
    assert outcome.counts.failure_types == ("TimeoutError",)


async def test_질문_후보_상한에_잘린_물음_수를_결과에_남깁니다() -> None:
    policy = load_policies().relations.model_copy(update={"max_candidates_per_question": 1})
    stage = RelationStage(
        FakeRelationLedger(),
        FakeLiveProgresses(),
        _Judge({}),
        policy,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    cut = sum(
        rule.accepts(ProposalKind.INSIGHT, ProposalKind.DECISION)
        for _, rule in policy.for_source(ProposalKind.INSIGHT)
    )
    outcome = await _finish(stage, _cycle([_arrival(cycle=("decision", "other"))]), 5.0)
    assert (outcome.counts.questions, outcome.counts.truncated_questions) == (cut, cut)
