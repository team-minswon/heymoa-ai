from collections.abc import Mapping, Sequence

import anyio
import pytest

from heymoa.application.dto.relations import RelationHistoryDto, RelationQueryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.relations import (
    RelationJudge,
    RelationJudgeError,
    RelationLedgerError,
)
from heymoa.application.services.relations.answers import RejectionReason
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
    assert ledger.cycle_keys == []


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


async def test_원장이_거절한_사건의_사유를_결과에_남깁니다() -> None:
    asserted = RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u1")
    ledger = FakeRelationLedger(rejected={asserted: "UNKNOWN_REVISION"})
    outcome = await _outcome(ledger, _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))
    assert outcome.counts.ledger_rejections == ("UNKNOWN_REVISION",)


async def test_원장이_사건을_거절해도_물은_도착은_판정받은_것으로_남깁니다() -> None:
    """같은 판으로 다시 물으면 같은 거절을 받습니다. 안 남기면 폴링이 tick 마다 판정을 다시 삽니다."""
    asserted = RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u1")
    arrivals = FakeLiveProgresses()
    ledger = FakeRelationLedger(rejected={asserted: "UNKNOWN_REVISION"})
    await _run(ledger, _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]), arrivals)
    assert await arrivals.find_judged_by_note_id(_NOTE) == frozenset({"insight"})


async def test_바퀴마다_다른_식별자로_원장에_덧붙입니다() -> None:
    """식별자는 멱등 키라, 앞 바퀴의 것을 다시 쓰면 서버가 이번 사건을 버리고 앞 응답을 돌려줍니다."""
    ledger = FakeRelationLedger()
    await _run(ledger, _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]))
    await _run(ledger, _Judge({"IMPLEMENTS": [1]}), _cycle([_arrival("action")]))
    assert len(set(ledger.cycle_keys)) == 2


async def test_도착과_열린_관계로_이어진_명제는_후보로_묻지_않습니다() -> None:
    """도착이 끝점이어도 같은 쌍입니다. 방향과 관계없이 뺍니다."""
    linked = RelationEdgeVo("decision", "action", "IMPLEMENTS")
    history = [RelationEventVo(RelationEventType.ASSERTED, linked, Actor.AI, 1, 1, "u0")]
    judge = _Judge({"IMPLEMENTS": [1]})
    await _run(FakeRelationLedger(history), judge, _cycle([_arrival("action")]))
    assert judge.queries == []


async def test_닫힌_관계로_이어졌던_명제는_다시_후보로_묻습니다() -> None:
    linked = RelationEdgeVo("decision", "action", "IMPLEMENTS")
    history = [
        RelationEventVo(RelationEventType.ASSERTED, linked, Actor.AI, 1, 1, "u0"),
        RelationEventVo(RelationEventType.WITHDRAWN, linked, Actor.AI, 1, 1, "u1"),
    ]
    judge = _Judge({"IMPLEMENTS": [1]})
    await _run(FakeRelationLedger(history), judge, _cycle([_arrival("action")]))
    assert len(judge.queries) == 1


async def test_한_바퀴의_두_도착이_서로를_가리키면_앞_관계만_남깁니다() -> None:
    """같은 바퀴의 도착은 서로의 후보이지만, 같은 쌍에 관계는 하나입니다."""
    ledger = FakeRelationLedger()
    arrivals = [_arrival("decision", cycle=("other",)), _arrival("other", cycle=("decision",))]
    await _run(ledger, _Judge({"DETAILS": [1]}), _cycle(arrivals))
    assert [event.edge for event in ledger.events] == [
        RelationEdgeVo("decision", "other", "DETAILS")
    ]


async def test_이미_이어진_쌍이라_버린_답을_사유와_함께_셉니다() -> None:
    arrivals = [_arrival("decision", cycle=("other",)), _arrival("other", cycle=("decision",))]
    outcome = await _outcome(FakeRelationLedger(), _Judge({"DETAILS": [1]}), _cycle(arrivals))
    assert [item.reason for item in outcome.rejections] == [RejectionReason.ALREADY_LINKED]


async def test_규칙을_어긴_이력이_있어도_바퀴를_돌리고_뺀_수를_남깁니다() -> None:
    asserted = RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")
    ledger = FakeRelationLedger([asserted, asserted])
    outcome = await _outcome(ledger, _Judge({"IMPLEMENTS": [1]}), _cycle([_arrival("action")]))
    assert outcome.counts.dropped_history == 1


async def test_응답을_잃은_덧붙이기의_반응은_다음_바퀴가_다시_쓰지_않습니다() -> None:
    """원장에는 들어갔는데 응답을 못 받았습니다. 다음 바퀴는 다시 읽은 이력에서 같은 반응을 봅니다."""
    asserted = RelationEventVo(RelationEventType.ASSERTED, _SUPPORTS, Actor.AI, 1, 1, "u0")

    class _LostResponse(FakeRelationLedger):
        lost = False

        async def save_all(
            self, note_id: Tsid, cycle_key: Tsid, events: Sequence[RelationEventVo]
        ) -> tuple[str | None, ...]:
            await super().save_all(note_id, cycle_key, events)
            if not self.lost:
                self.lost = True
                raise RelationLedgerError("응답 시간 초과")
            return (None,) * len(events)

    ledger = _LostResponse([asserted])
    cycle = _cycle(changes=[ObservedChange("decision", EndpointChange.CORRECT)])
    with pytest.raises(RelationLedgerError):
        await _run(ledger, _Judge({}), cycle)
    await _run(ledger, _Judge({}), cycle)
    assert len(ledger.events) == 2


async def test_원장이_읽지_못한_사건_수도_뺀_수에_더합니다() -> None:
    class _Undecodable(FakeRelationLedger):
        async def find_history_by_note_id(self, note_id: Tsid) -> RelationHistoryDto:
            return RelationHistoryDto(tuple(self.events), dropped=2)

    outcome = await _outcome(_Undecodable(), _Judge({}), _cycle([_arrival()]))
    assert outcome.counts.dropped_history == 2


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
    class _Down(FakeRelationLedger):
        async def save_all(
            self, note_id: Tsid, cycle_key: Tsid, events: Sequence[RelationEventVo]
        ) -> tuple[str | None, ...]:
            raise RelationLedgerError("503")

    arrivals = FakeLiveProgresses()
    with pytest.raises(RelationLedgerError):
        await _run(_Down(), _Judge({"SUPPORTS": [1]}), _cycle([_arrival()]), arrivals)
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
