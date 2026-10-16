"""분류 cycle 이 적용한 끝점 변화를 연결 워커에 적어 두는가(APP-924). cycle 은 관계를 부르지 않습니다."""

# ruff: noqa: F403, F405, I001
from tests.unit.application.live.dispatch.data import *
from tests.unit.application.live.dispatch.fakes import *

from collections.abc import Sequence

from heymoa.application.dto.live import ProposalDto
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange

TARGET = ProposalDto(new_tsid(), 2, ProposalKind.DECISION, "공급사를 바꾼다", False, 1, 1)


class _Progress(RelationProgress):
    def __init__(self, *, broken: bool = False) -> None:
        self.saved: list[EndpointChangeDto] = []
        self.broken = broken

    async def find_linked_proposals(self, note_id: Tsid) -> frozenset[str]:
        return frozenset()

    async def find_ready_proposals(self, note_id: Tsid) -> frozenset[str]:
        return frozenset()

    async def save_endpoint_changes(
        self, note_id: Tsid, changes: Sequence[EndpointChangeDto]
    ) -> None:
        if self.broken:
            raise RuntimeError("저장 실패")
        self.saved += changes

    async def find_endpoint_changes(self, note_id: Tsid) -> tuple[EndpointChangeDto, ...]:
        return ()

    async def record_relation_advance(
        self,
        note_id: Tsid,
        advance_key: Tsid,
        batches: int,
        proposal_ids: Sequence[str],
        change_count: int,
    ) -> None: ...


def _amending() -> FakeContextClassifier:
    change = ChangeDto(1, Operation.AMEND, TARGET, None, "공급사를 둘로 바꾼다", ())
    return FakeContextClassifier(replace(_result(), changes=(change,)))


def _runs() -> _ScriptedRuns:
    return _ScriptedRuns(snapshots=[_snapshot()], applies=[ApplyResultDto(ApplyStatus.APPLIED)])


async def test_적용한_변경_가운데_기존_명제를_바꾼_것을_적어_둔다() -> None:
    progress = _Progress()
    await _service(runs=_runs(), classifier=_amending(), endpoints=progress).tick()
    assert progress.saved == [
        EndpointChangeDto(TARGET.id.to_string(), EndpointChange.AMEND, TARGET.kind, TARGET.revision)
    ]


async def test_적어_두지_못해도_시도는_닫힌다() -> None:
    report = await _service(
        runs=_runs(), classifier=_amending(), endpoints=_Progress(broken=True)
    ).tick()
    assert report.notes[0].attempt_status is AttemptStatus.PROCESSED


async def test_적어_두지_못하면_보고에_오류_종류가_남는다() -> None:
    """빠진 관계 반응이 조용히 사라지지 않게 지표로 남깁니다."""
    report = await _service(
        runs=_runs(), classifier=_amending(), endpoints=_Progress(broken=True)
    ).tick()
    assert report.notes[0].endpoint_record_error_type == "RuntimeError"


class _WatchingProgress(_Progress):
    """적는 순간 그 회의의 시도가 아직 열려 있었는지 봅니다."""

    def __init__(self, repository: FakeLiveProgresses) -> None:
        super().__init__()
        self.repository = repository
        self.open_when_saved: list[bool] = []

    async def save_endpoint_changes(
        self, note_id: Tsid, changes: Sequence[EndpointChangeDto]
    ) -> None:
        self.open_when_saved.append(any(a.status.is_open for a in self.repository.log))
        await super().save_endpoint_changes(note_id, changes)


async def test_끝점_변화는_시도를_닫기_전에_적는다() -> None:
    """닫은 뒤에 적으면 그 사이 연결 워커가 회의 끝 마무리를 마쳐, 늦게 적힌 변화를 다시 보지 않습니다."""
    repository = FakeLiveProgresses()
    progress = _WatchingProgress(repository)
    await _service(
        runs=_runs(), classifier=_amending(), repository=repository, endpoints=progress
    ).tick()
    assert progress.open_when_saved == [True]
