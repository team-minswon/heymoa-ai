"""실시간 adapter 가 배치 하나의 실패를 그 배치에 가두는지 봅니다.

`LiveAdapter.rows` 는 조립(`subjects`)을 안에서 만들어 대역을 끼울 자리가 없어, 배치를 도는
함수를 직접 부릅니다. 배치 줄 수를 샘플 회의 발화 수로 두고 회의를 두 번 이어 붙여 배치를 둘로 만듭니다.
"""

from types import SimpleNamespace
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment.adapters import ADAPTERS, CASE_LOADERS
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.workflows.live import classify_session
from benchmarks.live.ledger import ProposalLedger
from tests.paths import DATASETS

_SESSION = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions[
    0
]
_OFFSET = max(line.sequence for line in _SESSION.utterances)
SESSION = _SESSION.model_copy(
    update={
        "utterances": (
            *_SESSION.utterances,
            *(
                line.model_copy(update={"sequence": line.sequence + _OFFSET})
                for line in _SESSION.utterances
            ),
        )
    }
)


class _FirstBatchFails:
    """첫 배치의 스냅숏만 못 읽습니다."""

    async def load_snapshot(self, note_id: str, *, from_sequence: int, to_sequence: int) -> Any:
        if from_sequence == 1:
            raise RuntimeError("스냅숏을 못 읽었습니다")
        return object()


class _Classifier:
    async def classify(self, snapshot: Any, *, run_key: str) -> Any:
        return SimpleNamespace(changes=[], drops=[], raw_delta_count=0)


async def test_실시간_배치_하나가_터져도_다음_배치를_분류한다() -> None:
    built = SimpleNamespace(
        live_runs=_FirstBatchFails(),
        classifier=_Classifier(),
        shortlist=SimpleNamespace(mirror=lambda snapshot: snapshot),
    )
    settings = SimpleNamespace(
        live=SimpleNamespace(batch_lines=len(_SESSION.utterances), feed_proposals=False)
    )
    run = SimpleNamespace(experiment="live-probe", condition="baseline", settings=settings)
    row = await classify_session(built, ProposalLedger(), SESSION, run)  # type: ignore[arg-type]
    assert ["error" in batch for batch in row["batches"]] == [True, False]


class _FailsOnce:
    """첫 분류 호출만 일시 오류를 냅니다."""

    def __init__(self) -> None:
        self.calls = 0

    async def classify(self, snapshot: Any, *, run_key: str) -> Any:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("일시 오류")
        return SimpleNamespace(changes=[], drops=[], raw_delta_count=0)


async def test_일시_오류로_실패한_배치는_다시_분류한다() -> None:
    built = SimpleNamespace(
        live_runs=SimpleNamespace(load_snapshot=_snapshot),
        classifier=_FailsOnce(),
        shortlist=SimpleNamespace(mirror=lambda snapshot: snapshot),
    )
    settings = SimpleNamespace(
        live=SimpleNamespace(batch_lines=len(SESSION.utterances), feed_proposals=False)
    )
    run = SimpleNamespace(experiment="live-probe", condition="baseline", settings=settings)
    row = await classify_session(built, ProposalLedger(), SESSION, run)  # type: ignore[arg-type]
    assert row["ok"]


async def _snapshot(note_id: str, *, from_sequence: int, to_sequence: int) -> Any:
    return object()


def test_모든_자리가_케이스를_읽는_법을_갖는다() -> None:
    """실행기에 없는 자리도 앞서 뜬 기록을 채점하려면 케이스를 읽어야 합니다."""
    assert set(CASE_LOADERS) == set(Workflow)


def test_분석_자리는_실행기에_없다() -> None:
    assert Workflow.ANALYSIS not in ADAPTERS
