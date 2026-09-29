"""관계 단계가 cycle 안에서 어떻게 끝나는가. 판정 장애가 적용된 cycle 을 흔들지 않는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from collections.abc import Mapping, Sequence

import anyio
import pytest

from heymoa.application.services.live_dispatch import cycle
from dataclasses import replace

from heymoa.application.dto.live import Proposal
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.interfaces.relations import RelationJudge, RelationJudgeError
from heymoa.application.services.relations.stage import RelationCounts, RelationStage
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEvent
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgressRepository
from tests.doubles.relations import FakeRelationLedger
from tests.doubles.ports import SnapshotShortlistIndex


class _BrokenJudge(RelationJudge):
    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        raise RelationJudgeError("장애")


def _proposal(number: int, kind: ProposalKind) -> Proposal:
    return Proposal(Tsid(number), 1, kind, f"명제 {number}", False, 1, 1)


async def test_관계_판정에_실패한_도착_수를_note_보고에_싣습니다() -> None:
    snapshot = replace(
        _snapshot(),
        proposals=(_proposal(1, ProposalKind.DECISION), _proposal(2, ProposalKind.ACTION_ITEM)),
    )
    repository = FakeLiveProgressRepository()
    stage = RelationStage(
        FakeRelationLedger(),
        repository,
        _BrokenJudge(),
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    report = await _service(runs=runs, repository=repository, relations=stage).tick()

    assert report.notes[0].relations == RelationCounts(judged=1, failed=1, questions=1)


class _CountingJudged(FakeLiveProgressRepository):
    def __init__(self) -> None:
        super().__init__()
        self.judged_calls = 0

    async def load_judged_propositions(self, note_id: Tsid) -> frozenset[str]:
        self.judged_calls += 1
        return await super().load_judged_propositions(note_id)


def _judged_cycle(repository: FakeLiveProgressRepository) -> LiveDispatchService:
    snapshot = replace(
        _snapshot(),
        proposals=(_proposal(1, ProposalKind.DECISION), _proposal(2, ProposalKind.ACTION_ITEM)),
    )
    stage = RelationStage(
        FakeRelationLedger(),
        repository,
        _BrokenJudge(),
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])
    return _service(runs=runs, repository=repository, relations=stage)


async def test_판정받은_명제는_진행_상태에서_읽고_따로_조회하지_않습니다() -> None:
    """잠근 뒤 읽은 진행 행에 이미 있습니다. 같은 행을 cycle 마다 한 번 더 읽던 자리입니다."""
    repository = _CountingJudged()

    await _judged_cycle(repository).tick()

    assert repository.judged_calls == 0


async def test_진행_상태에_판정받았다고_남은_명제는_다시_묻지_않습니다() -> None:
    repository = FakeLiveProgressRepository({NOTE: LiveProgress(NOTE, 0, None)})
    repository.relation_judged[NOTE] = {Tsid(1).to_string(), Tsid(2).to_string()}

    report = await _judged_cycle(repository).tick()

    assert report.notes[0].relations is None


class _HangingLedger(FakeRelationLedger):
    """관계 이력 서버가 답하지 않습니다."""

    async def load_events(self, note_id: Tsid) -> tuple[RelationEvent, ...]:
        await anyio.sleep_forever()
        raise AssertionError


async def test_관계_단계는_답하지_않는_이력_서버를_끝없이_기다리지_않습니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """관계 단계는 취소를 막고 돕니다. 상한이 없으면 종료가 끝없이 기다리고 임대가 먼저 끝납니다."""
    monkeypatch.setattr(cycle, "_RELATION_LEDGER_SECONDS", 0.01)
    lane = LANE.model_copy(update={"relation_timeout_seconds": 0.01})
    stage = RelationStage(
        _HangingLedger(),
        FakeLiveProgressRepository(),
        _BrokenJudge(),
        load_policies().relations,
        SnapshotShortlistIndex(),
        load_policies().live.retrieval,
    )
    snapshot = replace(
        _snapshot(),
        proposals=(_proposal(1, ProposalKind.DECISION), _proposal(2, ProposalKind.ACTION_ITEM)),
    )
    runs = _ScriptedRuns(snapshots=[snapshot], applies=[ApplyResult(ApplyStatus.APPLIED)])

    with anyio.fail_after(15):
        report = await _service(runs=runs, relations=stage, lane=lane).tick()

    assert report.notes[0].relation_error_type == "TimeoutError"


class _WatchingClose(FakeLiveProgressRepository):
    """관계 판정을 기록할 때 이 cycle 의 시도가 아직 열려 있었나를 남깁니다."""

    def __init__(self) -> None:
        super().__init__()
        self.open_while_judging: list[bool] = []

    async def record_judged_propositions(self, note_id: Tsid, propositions: Sequence[str]) -> None:
        self.open_while_judging.append(self.open_attempt(note_id) is not None)
        await super().record_judged_propositions(note_id, propositions)


async def test_시도는_관계_단계까지_마친_뒤에_닫습니다() -> None:
    """먼저 닫으면 다른 태스크가 다음 시도를 열어 같은 회의의 관계를 겹쳐 묻습니다."""
    repository = _WatchingClose()

    await _judged_cycle(repository).tick()

    assert repository.open_while_judging == [True]
