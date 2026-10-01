"""관계 흐름이 분류 cycle 과 따로 도는가. cycle 이 판정을 기다리지 않고, 판정 장애가 cycle 을 흔들지 않는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

import anyio

from heymoa.application.dto.live import Proposal
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import RelationJudge, RelationJudgeError
from heymoa.application.services.relations.flow import LiveRelationService
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgressRepository
from tests.doubles.relations import FakeRelationLedger
from tests.doubles.ports import SnapshotShortlistIndex
import anyio.lowlevel


class _GatedJudge(RelationJudge):
    """풀어 주기 전까지 답하지 않습니다. 물은 횟수를 셉니다."""

    def __init__(self) -> None:
        self.release = anyio.Event()
        self.asked = 0

    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        self.asked += 1
        await self.release.wait()
        return {}


class _BrokenJudge(RelationJudge):
    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        raise RelationJudgeError("장애")


def _proposal(number: int, kind: ProposalKind) -> Proposal:
    return Proposal(Tsid(number), 1, kind, f"명제 {number}", False, 1, 1)


def _with_arrivals() -> LiveSnapshot:
    return replace(
        _snapshot(),
        proposals=(_proposal(1, ProposalKind.DECISION), _proposal(2, ProposalKind.ACTION_ITEM)),
    )


def _relations(
    repository: FakeLiveProgressRepository, judge: RelationJudge, runs: LiveRuns
) -> LiveRelationService:
    stage = RelationStage(
        FakeRelationLedger(),
        repository,
        judge,
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    flow = LangGraphRelationFlow(stage, judge_seconds=5, ledger_seconds=5, max_concurrency=2)
    return LiveRelationService(flow, runs, repository, notes_per_tick=8)


def _applying() -> _ScriptedRuns:
    return _ScriptedRuns(snapshots=[_with_arrivals()], applies=[ApplyResult(ApplyStatus.APPLIED)])


async def _until(condition: Callable[[], bool]) -> None:
    with anyio.fail_after(2):
        while not condition():
            await anyio.lowlevel.checkpoint()


async def test_분류_시도는_관계_판정을_기다리지_않고_닫힙니다() -> None:
    repository, judge, runs = FakeLiveProgressRepository(), _GatedJudge(), _applying()
    relations = _relations(repository, judge, runs)

    async with relations.serving():
        with anyio.fail_after(2):
            report = await _service(runs=runs, repository=repository, relations=relations).tick()
        judge.release.set()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_같은_회의의_흐름이_돌고_있으면_새로_띄우지_않습니다() -> None:
    """겹쳐 띄우면 같은 도착을 두 번 묻습니다."""
    judge = _GatedJudge()
    relations = _relations(FakeLiveProgressRepository(), judge, _ScriptedRuns())

    async with relations.serving():
        await relations.start_relations(_with_arrivals(), ())
        await _until(lambda: judge.asked == 1)
        await relations.start_relations(_with_arrivals(), ())
        judge.release.set()

    assert (judge.asked, (await relations.tick()).skipped) == (1, 1)


async def test_신호가_없어도_폴링이_판정_안_받은_명제를_잇습니다() -> None:
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 1, None)})
    repository.indexed_open[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}
    runs = _ScriptedRuns(snapshots=[_with_arrivals()])

    await _relations(repository, _BrokenJudge(), runs).tick()

    assert repository.relation_judged[NOTE] == {Tsid(1).to_string(), Tsid(2).to_string()}


async def test_관계_판정이_실패해도_분류_시도는_처리로_닫힙니다() -> None:
    repository, runs = FakeLiveProgressRepository(), _applying()
    relations = _relations(repository, _BrokenJudge(), runs)

    async with relations.serving():
        report = await _service(runs=runs, repository=repository, relations=relations).tick()

    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED
