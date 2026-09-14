"""실시간 adapter 가 배치 하나의 실패를 그 배치에 가두는지 봅니다.

`LiveAdapter.rows` 는 조립(`subjects`)을 안에서 만들어 대역을 끼울 자리가 없어, 배치를 도는
함수를 직접 부릅니다. 샘플 회의는 발화가 여섯 줄이라 배치가 하나뿐이어서 두 번 이어 붙입니다.
"""

from types import SimpleNamespace
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment.adapters import _classify_session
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
    run = SimpleNamespace(experiment="live-probe", condition="baseline")
    row = await _classify_session(built, SESSION, run)  # type: ignore[arg-type]
    assert ["error" in batch for batch in row["batches"]] == [True, False]
