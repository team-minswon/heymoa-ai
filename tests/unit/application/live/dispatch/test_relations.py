"""관계 흐름이 분류 cycle 과 따로 도는가. cycle 이 판정을 기다리지 않고, 판정 장애가 cycle 을 흔들지 않는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

import pytest

import anyio

from heymoa.application.dto.live import ProposalDto
from heymoa.application.dto.relations import RelationCountsDto, RelationQueryDto
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import (
    RelationFlow,
    RelationJudge,
    RelationJudgeError,
    RelationLedgerAuthError,
    RelationLedgerError,
    RelationLedgerRejectedError,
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
    return _service_for(flow, repository, runs)


class _Seconds:
    """`monotonic` 대역입니다. 테스트가 시간을 옮깁니다."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _service_for(
    flow: RelationFlow,
    repository: FakeLiveProgresses,
    runs: LiveRuns | None = None,
    clock: _Seconds | None = None,
) -> LiveRelationService:
    """물러나기는 5 초에서 두 배씩 300 초까지, 재시도 창은 한 시간, 예상 밖 오류는 세 번입니다."""
    return LiveRelationService(
        flow,
        runs or _ScriptedRuns(),
        repository,
        repository,
        notes_per_tick=8,
        lease_seconds=60,
        backoff_seconds=5,
        backoff_max_seconds=300,
        retry_window_seconds=3600,
        failure_limit=3,
        monotonic=clock or _Seconds(),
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


async def test_끝난_회의의_신호도_판정합니다() -> None:
    """회의 끝의 남은 도착분도 실시간 관계 흐름이 끝까지 판정합니다(APP-922)."""
    judge = _GatedJudge()
    judge.release.set()
    relations = _relations(FakeLiveProgresses(), judge, _ScriptedRuns())
    ended = replace(_with_arrivals(), meeting_ended=True, boundary_sequence=1)

    await relations.start_relations(ended, ())

    assert judge.asked == 1


async def test_폴링이_끝난_회의의_남은_도착을_판정합니다() -> None:
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    ended = replace(_with_arrivals(), meeting_ended=True, boundary_sequence=1)

    await _relations(repository, _BrokenJudge(), _ScriptedRuns(snapshots=[ended])).tick()

    assert repository.relation_judged[NOTE] == {Tsid(1).to_string(), Tsid(2).to_string()}


async def test_도는_동안_온_닫힘은_다음_실행에서_끝점_반응을_냅니다() -> None:
    decision, action = _with_arrivals().proposals
    # 결정과 실행 항목은 이미 이어져 서로를 묻지 않습니다. 새 실행 항목의 도착이 판정을 붙잡습니다.
    snapshot = replace(
        _with_arrivals(), proposals=(decision, action, _proposal(3, ProposalKind.ACTION_ITEM))
    )
    edge = RelationEdgeVo(decision.id.to_string(), action.id.to_string(), "IMPLEMENTS")
    ledger = FakeRelationLedger(
        [RelationEventVo(RelationEventType.ASSERTED, edge, Actor.AI, 1, 1, "u0")]
    )
    judge = _GatedJudge()
    relations = _relations(FakeLiveProgresses(), judge, _ScriptedRuns(), ledger)
    retract = ChangeDto(1, Operation.RETRACT, decision, None, None, ())

    async with relations.open_slots():
        await relations.start_relations(snapshot, ())
        await _until(lambda: judge.asked == 1)
        await relations.start_relations(snapshot, (retract,))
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
    clock, flow = _Seconds(), _FailingOnceFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    correct = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())

    await relations.start_relations(_with_arrivals(), (correct,))
    clock.now = 5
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


_CORRECT = ChangeDto(1, Operation.CORRECT, _proposal(1, ProposalKind.DECISION), None, None, ())


async def test_실패한_흐름은_물러날_시간이_지나기_전에는_다시_돌지_않는다() -> None:
    """장애 동안 tick 마다 판정 호출과 원장 요청을 되풀이하지 않습니다."""
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))

    clock.now = 4
    await relations.tick()

    assert flow.calls == 1


async def test_물러날_시간은_실패마다_두_배로_늘어난다() -> None:
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))
    clock.now = 5
    await relations.tick()

    clock.now = 14
    await relations.tick()

    assert flow.calls == 2


async def test_물러나는_동안_온_신호는_띄우지_않고_합쳐_둔다() -> None:
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))

    await relations.start_relations(_with_arrivals(), ())

    assert flow.calls == 1


class _GatedFailingFlow(_AlwaysFailingFlow):
    """풀어 주기 전까지 붙잡혀 있다가 실패합니다."""

    def __init__(self) -> None:
        super().__init__()
        self.release = anyio.Event()

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        await self.release.wait()
        raise RelationLedgerError("이력을 쓰지 못했습니다")


async def test_도는_동안_합쳐_둔_신호는_앞_흐름이_실패하면_물러날_때까지_돌지_않는다() -> None:
    """장애 중에 신호가 이어져도 실패 직후 원장을 다시 부르지 않습니다."""
    flow = _GatedFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses())

    async with relations.open_slots():
        await relations.start_relations(_with_arrivals(), (_CORRECT,))
        await _until(lambda: flow.calls == 1)
        await relations.start_relations(_with_arrivals(), (_CORRECT,))
        flow.release.set()

    assert flow.calls == 1


async def test_재시도_창을_넘긴_끝점_변화는_버린다() -> None:
    """일시 장애가 창 너머로 이어지면 그 사이 쌓인 변화를 버립니다. 나머지는 창 안에서 끝까지 다시 돕니다."""
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))
    clock.now = 3600
    report = await relations.tick()
    clock.now = 10_000
    await relations.tick()

    assert (flow.calls, report.skipped) == (2, {RelationSkip.EXHAUSTED: 1})


class _RejectedFlow(_AlwaysFailingFlow):
    """원장이 요청을 받지 않습니다. 다시 해도 같습니다."""

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        raise RelationLedgerRejectedError("400")


def _polled(
    flow: RelationFlow, *, ended: bool = False, clock: _Seconds | None = None
) -> tuple[LiveRelationService, FakeLiveProgresses]:
    """판정 대기 회의 하나와, 판정 안 받은 열린 명제 둘을 둡니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, 1 if ended else None)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    runs = _ScriptedRuns(snapshots=[_with_arrivals()] * 20)
    return _service_for(flow, repository, runs, clock), repository


async def test_다_판정한_대기_회의는_흐름_없이_표시만_지운다() -> None:
    flow = _AlwaysFailingFlow()
    service, repository = _polled(flow)
    repository.relation_judged[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}

    await service.tick()

    assert (flow.calls, repository.relation_drained) == (0, {NOTE: 1})


class _Implements(RelationJudge):
    async def judge_relations(self, query: RelationQueryDto) -> Mapping[str, Sequence[int]]:
        return {"IMPLEMENTS": [1]}


class _DownForWrites(FakeRelationLedger):
    """처음 `outages` 번의 덧붙이기는 일시 장애로 실패합니다."""

    def __init__(self, outages: int) -> None:
        super().__init__()
        self.outages = outages

    async def save_all(
        self, note_id: Tsid, cycle_key: Tsid, events: Sequence[RelationEventVo]
    ) -> tuple[str | None, ...]:
        if self.outages:
            self.outages -= 1
            raise RelationLedgerError("503")
        return await super().save_all(note_id, cycle_key, events)


async def test_원장이_열_번_잇달아_막혀도_돌아오면_관계를_쓰고_버리지_않는다() -> None:
    """일시 장애는 버리는 횟수에 세지 않습니다. 원장이 돌아올 때까지 물러나며 다시 돕니다."""
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    ledger, clock = _DownForWrites(10), _Seconds()
    stage = RelationStage(
        ledger,
        repository,
        _Implements(),
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    flow = LangGraphRelationFlow(stage, judge_seconds=5, ledger_seconds=5, max_concurrency=2)
    runs = _ScriptedRuns(snapshots=[_with_arrivals()] * 11)
    service = _service_for(flow, repository, runs, clock)

    skipped: list[RelationSkip] = []
    for _ in range(11):
        skipped += (await service.tick()).skipped
        clock.now += 300

    assert (len(ledger.events), RelationSkip.EXHAUSTED in skipped) == (1, False)


async def test_재시도_창을_넘긴_폴링_회의는_남은_도착을_판정받은_것으로_적고_버린다() -> None:
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    service, repository = _polled(flow, clock=clock)
    await service.tick()
    clock.now = 3600

    report = await service.tick()

    assert (flow.calls, repository.relation_drained, report.skipped) == (
        1,
        {NOTE: 1},
        {RelationSkip.EXHAUSTED: 1},
    )


async def test_원장이_요청을_거절하면_다시_묻지_않고_버린다() -> None:
    flow = _RejectedFlow()
    service, repository = _polled(flow)
    await service.tick()
    await service.tick()

    assert (flow.calls, repository.relation_judged[NOTE]) == (
        1,
        {Tsid(1).to_string(), Tsid(2).to_string()},
    )


async def test_끝난_회의의_남은_도착_수를_보고합니다() -> None:
    service, _ = _polled(_AlwaysFailingFlow(), ended=True)
    assert (await service.tick()).ended_unjudged == (2,)


async def test_원장이_거절한_흐름의_끝점_변화는_다시_띄우지_않는다() -> None:
    clock, flow = _Seconds(), _RejectedFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)

    await relations.start_relations(_with_arrivals(), (_CORRECT,))
    clock.now = 10_000
    await relations.tick()

    assert flow.calls == 1


class _BuggyFlow(_AlwaysFailingFlow):
    """코드 결함처럼 예상 밖 오류를 냅니다."""

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        raise KeyError("결함")


async def test_물러나는_회의는_판정_대기_순서를_뒤로_미룬다() -> None:
    """앞자리에 남으면 같은 회의들이 폴링 몫을 다 차지해 다른 회의가 밀립니다."""
    service, repository = _polled(_AlwaysFailingFlow())
    await service.tick()
    assert repository.deferred == [NOTE]


async def test_도착을_다_판정해도_붙잡힌_변화가_있으면_계속_물러난다() -> None:
    """표시만 지우는 정리가 물러남을 지우면 실패한 변화가 tick 마다 다시 돕니다."""
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    repository = FakeLiveProgresses({NOTE: LiveProgressDto(NOTE, 1, None)})
    relations = _service_for(flow, repository, clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))
    clock.now = 5
    await relations.tick()

    clock.now = 6
    await relations.tick()

    assert flow.calls == 2


async def test_예상_밖_오류는_배달_상한만큼만_다시_돌고_버린다() -> None:
    """결함을 재시도 창 내내 되풀이하면 판정 호출을 수십 번 다시 삽니다."""
    clock, flow = _Seconds(), _BuggyFlow()
    service, repository = _polled(flow, clock=clock)
    skipped: list[RelationSkip] = []
    for _ in range(5):
        skipped += (await service.tick()).skipped
        clock.now += 300

    assert (flow.calls, RelationSkip.EXHAUSTED in skipped) == (3, True)


async def test_신호로_띄운_흐름이_거절되면_다음_폴링은_다시_묻지_않고_버린다() -> None:
    flow = _RejectedFlow()
    service, repository = _polled(flow)
    await service.start_relations(_with_arrivals(), (_CORRECT,))

    await service.tick()

    assert (flow.calls, repository.relation_judged[NOTE]) == (
        1,
        {Tsid(1).to_string(), Tsid(2).to_string()},
    )


async def test_물러날_시간은_상한에서_더_늘지_않는다() -> None:
    """5 초에서 두 배씩 늘다가 300 초에서 멈춥니다. 상한이 없으면 일곱째 실패 뒤 320 초를 기다립니다."""
    clock, flow = _Seconds(), _AlwaysFailingFlow()
    relations = _service_for(flow, FakeLiveProgresses(), clock=clock)
    await relations.start_relations(_with_arrivals(), (_CORRECT,))

    for now in (5, 15, 35, 75, 155, 315, 615):
        clock.now = now
        await relations.tick()

    assert flow.calls == 8


class _UnauthorizedFlow(_AlwaysFailingFlow):
    """원장이 우리 내부 토큰을 받지 않습니다. 설정을 고치면 같은 요청이 통과합니다."""

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        self.calls += 1
        raise RelationLedgerAuthError("401")


async def test_원장이_내부_토큰을_거절해도_버리지_않고_물러나며_다시_돈다() -> None:
    """버리면 토큰을 고치는 동안 온 도착의 관계를 잃습니다."""
    clock, flow = _Seconds(), _UnauthorizedFlow()
    service, _ = _polled(flow, clock=clock)
    skipped: list[RelationSkip] = []
    for _ in range(5):
        skipped += (await service.tick()).skipped
        clock.now += 300

    assert (flow.calls, RelationSkip.EXHAUSTED in skipped) == (5, False)


class _DeferDown(FakeLiveProgresses):
    async def defer_mark(self, note_id: Tsid) -> None:
        raise ConnectionError("DB 끊김")


async def test_판정_대기_순서를_못_미뤄도_tick_은_멈추지_않고_경고를_남깁니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository = _DeferDown({NOTE: LiveProgressDto(NOTE, 1, None)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    service = _service_for(
        _AlwaysFailingFlow(), repository, _ScriptedRuns(snapshots=[_with_arrivals()])
    )

    with caplog.at_level(logging.WARNING):
        await service.tick()

    assert [r.levelno for r in caplog.records if "미루기 실패" in r.getMessage()] == [
        logging.WARNING
    ]
