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
