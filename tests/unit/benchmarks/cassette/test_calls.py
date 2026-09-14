"""호출 전략이 모드마다 예산과 녹음을 어떻게 요구하는지 봅니다. 모델을 부르지 않습니다."""

from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import Pricing
from benchmarks.cassette.calls import LiveCalls, RecordedCalls, ReplayedCalls, calls_for
from benchmarks.cassette.store import Mode


def _budget(tmp_path: Path) -> Budget:
    return Budget(
        Decimal(1), Pricing("2026-09-14", "https://example.test", {}, "0"), Ledger(tmp_path / "l")
    )


def _gateway() -> httpx.AsyncBaseTransport:
    raise AssertionError("게이트웨이를 만들지 않아야 합니다")


def test_재생은_녹음_폴더가_없으면_거절한다(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="녹음"):
        ReplayedCalls().require_budget(tmp_path / "없음", None)


def test_재생은_예산을_쓰지_않는다(tmp_path: Path) -> None:
    assert ReplayedCalls().require_budget(tmp_path, _budget(tmp_path)) is None


def test_녹음은_예산이_없으면_거절한다(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="예산"):
        RecordedCalls(_gateway).require_budget(tmp_path, None)


def test_녹음은_받은_예산을_쓴다(tmp_path: Path) -> None:
    budget = _budget(tmp_path)
    assert RecordedCalls(_gateway).require_budget(tmp_path, budget) is budget


@pytest.mark.parametrize(
    ("mode", "kind"),
    [(Mode.RECORD, RecordedCalls), (Mode.REPLAY, ReplayedCalls), (Mode.LIVE, LiveCalls)],
    ids=str,
)
def test_모드마다_전략_하나를_고른다(mode: Mode, kind: type) -> None:
    assert type(calls_for(mode, _gateway)) is kind


def test_녹음_전략은_manifest_에_녹음으로_남는다() -> None:
    assert RecordedCalls(_gateway).mode is Mode.RECORD
