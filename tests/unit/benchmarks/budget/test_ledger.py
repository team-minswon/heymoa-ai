from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.budget.ledger import BudgetExceededError, BudgetLedger


def _ledger() -> BudgetLedger:
    return BudgetLedger(total_usd=Decimal("10.00"), max_experiments=2)


def test_자리를_잡으면_예약에_남는다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("3.00"))
    assert ledger.reserved_usd == Decimal("3.00")


def test_같은_상한으로_다시_잡는_것은_통과다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("3.00"))
    assert ledger.reserve("v001", Decimal("3.00")).max_usd == Decimal("3.00")


def test_상한을_바꿔_다시_잡으면_거부한다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("3.00"))
    with pytest.raises(ValueError, match="바꾸지 않습니다"):
        ledger.reserve("v001", Decimal("9.00"))


def test_총액을_넘는_예약은_거부한다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("8.00"))
    with pytest.raises(BudgetExceededError, match="총액"):
        ledger.reserve("v002", Decimal("5.00"))


def test_실험_수를_넘으면_거부한다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("1.00"))
    ledger.reserve("v002", Decimal("1.00"))
    with pytest.raises(BudgetExceededError, match="최대"):
        ledger.reserve("v003", Decimal("1.00"))


def test_자리를_안_잡고_쓰면_거부한다() -> None:
    with pytest.raises(BudgetExceededError, match="자리를 안"):
        _ledger().record("v001", Decimal("0.01"))


def test_자리를_안_잡은_실험은_적을_수_없다() -> None:
    """예약 없이 쓴 값이 쌓이면 상한이 무엇을 지켰는지 말할 수 없습니다."""
    with pytest.raises(BudgetExceededError, match="자리를 안 잡았습니다"):
        _ledger().record("v001", Decimal("0.01"))


def test_쓴_값이_쌓인다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("1.00"))
    ledger.record("v001", Decimal("0.30"))
    ledger.record("v001", Decimal("0.20"))
    assert ledger.spent_usd == Decimal("0.50")


def test_쓰고_되읽으면_예약이_남는다(tmp_path: Path) -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("3.00"))
    ledger.write(tmp_path / "ledger.json")
    read = BudgetLedger.read(
        tmp_path / "ledger.json", total_usd=Decimal("10.00"), max_experiments=2
    )
    assert read.reserved_usd == Decimal("3.00")


def test_원장이_없으면_빈_원장이다(tmp_path: Path) -> None:
    read = BudgetLedger.read(tmp_path / "없다.json", total_usd=Decimal("10.00"), max_experiments=2)
    assert read.reserved_usd == Decimal(0)


def test_상한을_넘겨도_쓴_값을_적는다() -> None:
    """적기를 거절하면 다음 실행이 남은 예산을 실제보다 많다고 봅니다."""
    ledger = _ledger()
    ledger.reserve("v001", Decimal("1.00"))
    ledger.record("v001", Decimal("1.50"))
    assert ledger.spent["v001"] == Decimal("1.50")


def test_쓴_만큼_잔액이_준다() -> None:
    ledger = _ledger()
    ledger.reserve("v001", Decimal("1.00"))
    ledger.record("v001", Decimal("0.40"))
    assert ledger.remaining("v001") == Decimal("0.60")


def test_다_쓰면_잔액이_0_이다() -> None:
    """재실행이 상한을 통째로 다시 받으면 안 됩니다."""
    ledger = _ledger()
    ledger.reserve("v001", Decimal("1.00"))
    ledger.record("v001", Decimal("2.00"))
    assert ledger.remaining("v001") == Decimal(0)
