"""관계 흐름이 분류 cycle 과 따로 도는가. cycle 이 판정을 기다리지 않고, 판정 장애가 cycle 을 흔들지 않는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

import anyio

from heymoa.application.dto.live import ProposalDto
from heymoa.application.dto.relations import RelationCountsDto, RelationQueryDto
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import (
    RelationFlow,
    RelationJudge,
    RelationJudgeError,
    RelationLedgerError,
)
from heymoa.application.services.relations.live_relation_service import (
    LiveRelationService,
    RelationSkip,
)
from heymoa.application.services.relations.stage import RelationStage
from heymoa.application.dto.live.change import ChangeDto
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventVo,
    RelationEventType,
    RelationStatus,
    fold_relation_events,
)
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgresses
from tests.doubles.relations import FakeRelationLedger
from tests.doubles.ports import SnapshotShortlistIndex
import anyio.lowlevel


class _GatedJudge(RelationJudge):
    """풀어 주기 전까지 답하지 않습니다. 물은 횟수를 셉니다."""

    def __init__(self) -> None:
        self.release = anyio.Event()
        self.asked = 0

    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        self.asked += 1
        await self.release.wait()
        return {}


class _BrokenJudge(RelationJudge):
    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        raise RelationJudgeError("장애")


def _proposal(number: int, kind: ProposalKind) -> ProposalDto:
    return ProposalDto(Tsid(number), 1, kind, f"명제 {number}", False, 1, 1)


def _with_arrivals() -> LiveSnapshotDto:
    return replace(
        _snapshot(),
        proposals=(_proposal(1, ProposalKind.DECISION), _proposal(2, ProposalKind.ACTION_ITEM)),
    )


def _relations(
    repository: FakeLiveProgresses,
    judge: RelationJudge,
    runs: LiveRuns,
    ledger: FakeRelationLedger | None = None,
) -> LiveRelationService:
    stage = RelationStage(
        ledger or FakeRelationLedger(),
        repository,
        judge,
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    flow = LangGraphRelationFlow(stage, judge_seconds=5, ledger_seconds=5, max_concurrency=2)
    return LiveRelationService(
        flow, runs, repository, repository, notes_per_tick=8, lease_seconds=60, retry_limit=3
    )


def _applying() -> _ScriptedRuns:
    return _ScriptedRuns(
        snapshots=[_with_arrivals()], applies=[ApplyResultDto(ApplyStatus.APPLIED)]
    )


async def _until(condition: Callable[[], bool]) -> None:
    with anyio.fail_after(2):
        while not condition():
            await anyio.lowlevel.checkpoint()


async def test_분류_시도는_관계_판정을_기다리지_않고_닫힙니다() -> None:
    repository, judge, runs = FakeLiveProgresses(), _GatedJudge(), _applying()
    relations = _relations(repository, judge, runs)

    async with relations.open_slots():
        with anyio.fail_after(2):
            report = await _service(runs=runs, repository=repository, relations=relations).tick()
        judge.release.set()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_같은_회의의_흐름이_돌고_있으면_겹쳐_돌리지_않고_합쳐_둡니다() -> None:
    """겹쳐 띄우면 같은 도착을 두 번 묻습니다. 합쳐 둔 신호의 재실행은 이미 물은 도착을 다시 묻지 않습니다."""
    judge = _GatedJudge()
    relations = _relations(FakeLiveProgresses(), judge, _ScriptedRuns())

    async with relations.open_slots():
        await relations.start_relations(_with_arrivals(), ())
        await _until(lambda: judge.asked == 1)
        await relations.start_relations(_with_arrivals(), ())
        judge.release.set()

    assert (judge.asked, (await relations.tick()).coalesced) == (1, 1)


async def test_끝난_회의의_신호로는_판정하지_않습니다() -> None:
    """끝난 회의의 관계는 회의 뒤 분석의 RELATIONS 가 맡습니다."""
    judge = _GatedJudge()
    judge.release.set()
    relations = _relations(FakeLiveProgresses(), judge, _ScriptedRuns())
    ended = replace(_with_arrivals(), meeting_ended=True, boundary_sequence=1)

    await relations.start_relations(ended, ())

    assert (judge.asked, (await relations.tick()).skipped) == (0, {RelationSkip.ENDED: 1})


async def test_도는_동안_온_닫힘은_다음_실행에서_끝점_반응을_냅니다() -> None:
    decision, action = _with_arrivals().proposals
    # 출발을 결정에 두어 이력이 가로막지 않게 합니다. 실행 항목의 도착이 판정을 붙잡습니다.
    edge = RelationEdgeVo(decision.id.to_string(), action.id.to_string(), "IMPLEMENTS")
    ledger = FakeRelationLedger(
        [RelationEventVo(RelationEventType.ASSERTED, edge, Actor.AI, 1, 1, "u0")]
    )
    judge = _GatedJudge()
    relations = _relations(FakeLiveProgresses(), judge, _ScriptedRuns(), ledger)
    retract = ChangeDto(1, Operation.RETRACT, decision, None, None, ())

    async with relations.open_slots():
        await relations.start_relations(_with_arrivals(), ())
        await _until(lambda: judge.asked == 1)
        await relations.start_relations(_with_arrivals(), (retract,))
        judge.release.set()

    assert fold_relation_events(ledger.events)[edge].status is RelationStatus.INVALID


async def test_신호가_없어도_폴링이_판정_안_받은_명제를_잇습니다() -> None:
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    runs = _ScriptedRuns(snapshots=[_with_arrivals()])

    await _relations(repository, _BrokenJudge(), runs).tick()

    assert repository.relation_judged[NOTE] == {Tsid(1).to_string(), Tsid(2).to_string()}


async def test_관계_판정이_실패해도_분류_시도는_처리로_닫힙니다() -> None:
    repository, runs = FakeLiveProgresses(), _applying()
    relations = _relations(repository, _BrokenJudge(), runs)

    async with relations.open_slots():
        report = await _service(runs=runs, repository=repository, relations=relations).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


class _UnreadableLedger(FakeRelationLedger):
    async def find_all_by_note_id(self, note_id: Tsid) -> tuple[RelationEventVo, ...]:
        raise RuntimeError("이력 장애")


async def test_관계_이력을_못_읽어도_분류_시도는_처리로_닫힙니다() -> None:
    """판정 장애는 도착 하나에서 멈추지만, 이력 장애는 흐름 전체를 깨고 흐름의 격리가 받아야 합니다."""
    repository, runs = FakeLiveProgresses(), _applying()
    relations = _relations(repository, _GatedJudge(), runs, _UnreadableLedger())

    async with relations.open_slots():
        report = await _service(runs=runs, repository=repository, relations=relations).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


class _FailingOnceFlow(RelationFlow):
    """첫 흐름은 이력을 못 써 실패하고, 그 뒤로는 받은 끝점 변화를 기록합니다."""

    def __init__(self) -> None:
        self.failed = False
        self.changes: list[ChangeDto] = []

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        if not self.failed:
            self.failed = True
            raise RelationLedgerError("이력을 쓰지 못했습니다")
        self.changes += changes
        return None


async def test_흐름이_실패한_끝점_변화는_다음_tick_에_다시_돈다() -> None:
    """폴링은 끝점 변화를 다시 찾지 못합니다. 실패한 흐름이 변화를 버리면 그 변화는 사라집니다."""
    repository = FakeLiveProgresses()
    flow = _FailingOnceFlow()
    relations = LiveRelationService(
        flow,
        _ScriptedRuns(),
        repository,
        repository,
        notes_per_tick=8,
        lease_seconds=60,
        retry_limit=3,
    )
    correct = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())

    await relations.start_relations(_with_arrivals(), (correct,))
    await relations.tick()

    assert flow.changes == [correct]


class _AlwaysFailingFlow(RelationFlow):
    """이력 쓰기가 계속 실패합니다. 불린 횟수를 셉니다."""

    def __init__(self) -> None:
        self.calls = 0

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        raise RelationLedgerError("이력을 쓰지 못했습니다")


async def test_계속_실패하는_끝점_변화는_재시도_상한까지만_다시_돈다() -> None:
    """상한이 없으면 tick 마다 판정 호출까지 되풀이됩니다."""
    repository = FakeLiveProgresses()
    flow = _AlwaysFailingFlow()
    relations = LiveRelationService(
        flow,
        _ScriptedRuns(),
        repository,
        repository,
        notes_per_tick=8,
        lease_seconds=60,
        retry_limit=3,
    )
    correct = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())

    await relations.start_relations(_with_arrivals(), (correct,))
    for _ in range(5):
        await relations.tick()

    assert flow.calls == 3


async def test_앞_변화가_실패를_쌓아도_새_끝점_변화는_자기_상한만큼_다시_돈다() -> None:
    """실패를 회의 단위로 세면 새 변화가 앞 변화의 실패를 물려받아 한 번 만에 버려집니다."""
    repository = FakeLiveProgresses()
    flow = _AlwaysFailingFlow()
    relations = LiveRelationService(
        flow,
        _ScriptedRuns(),
        repository,
        repository,
        notes_per_tick=8,
        lease_seconds=60,
        retry_limit=3,
    )
    first = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())
    second = ChangeDto(2, Operation.CORRECT, _proposal(2, ProposalKind.ACTION_ITEM), None, None, ())

    await relations.start_relations(_with_arrivals(), (first,))
    await relations.tick()
    await relations.start_relations(_with_arrivals(), (second,))
    for _ in range(5):
        await relations.tick()

    assert flow.calls == 5


async def test_회의가_끝나면_보류된_끝점_변화를_다시_띄우지_않는다() -> None:
    """끝난 회의의 관계는 회의 뒤 분석이 맡습니다. 보류를 남기면 다음 tick 이 끝나기 전 스냅숏으로 다시 돕니다."""
    repository = FakeLiveProgresses()
    flow = _AlwaysFailingFlow()
    relations = LiveRelationService(
        flow,
        _ScriptedRuns(),
        repository,
        repository,
        notes_per_tick=8,
        lease_seconds=60,
        retry_limit=3,
    )
    correct = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())

    await relations.start_relations(_with_arrivals(), (correct,))
    await relations.start_relations(
        replace(_with_arrivals(), meeting_ended=True, boundary_sequence=1), ()
    )
    await relations.tick()

    assert flow.calls == 1
