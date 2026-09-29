"""관계 단계가 cycle 안에서 어떻게 끝나는가. 판정 장애가 적용된 cycle 을 흔들지 않는가."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from collections.abc import Mapping, Sequence
from dataclasses import replace

from heymoa.application.dto.live import Proposal
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.interfaces.relations import RelationJudge, RelationJudgeError
from heymoa.application.services.relations.stage import RelationCounts, RelationStage
from heymoa.domain.value_objects.proposal import ProposalKind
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
