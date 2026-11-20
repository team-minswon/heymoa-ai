from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.budget.ledger import Ledger, LedgerEntry, Role


def _entry(
    experiment: str = "exp-a",
    usd: Decimal | None = Decimal("0.5"),
    actual: Decimal | None = None,
) -> LedgerEntry:
    return LedgerEntry(
        experiment=experiment,
        sequence=1,
        role=Role.PRODUCT,
        model="test/model",
        input_tokens=10,
        cache_read_tokens=0,
        cache_write_tokens=0,
        reasoning_tokens=0,
        output_tokens=5,
        estimated_usd=usd,
        actual_usd=actual,
    )


def test_원장이_없으면_쓴_값은_0이다(tmp_path: Path) -> None:
    assert Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a") == Decimal(0)


def test_같은_이름의_줄을_더한다(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(_entry())
    ledger.append(_entry())
    assert ledger.spent_by("exp-a") == Decimal("1.0")


def test_다른_이름은_안_더한다(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(_entry("exp-b"))
    assert ledger.spent_by("exp-a") == Decimal(0)


def test_실비가_있는_줄은_실비로_없는_줄은_추정으로_더한다(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(_entry(actual=Decimal("0.1")))
    ledger.append(_entry())
    assert ledger.spent_by("exp-a") == Decimal("0.6")


def test_실비가_0인_줄은_추정이_아니라_0으로_더한다(tmp_path: Path) -> None:
    """무료 응답의 실비 0 을 「실비 없음」으로 읽으면 추정이 잔액을 깎습니다."""
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(_entry(actual=Decimal(0)))
    assert ledger.spent_by("exp-a") == Decimal(0)


def test_실비_칸이_없는_옛_줄은_추정으로_더한다(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"experiment": "exp-a", "estimated_usd": "0.5"}\n', encoding="utf-8")
    assert Ledger(path).spent_by("exp-a") == Decimal("0.5")


def test_값을_못_매긴_줄은_합에_없다(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(_entry(usd=None))
    assert ledger.spent_by("exp-a") == Decimal(0)


def test_적자마자_파일에_남는다(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    Ledger(path).append(_entry())
    assert '"estimated_usd": "0.5"' in path.read_text(encoding="utf-8")


def test_깨진_줄은_건너뛰지_않는다(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    Ledger(path).append(_entry())
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"experiment": "exp-a", "estim')
    with pytest.raises(ValueError, match="원장 줄을 읽을 수 없습니다"):
        Ledger(path).spent_by("exp-a")


def test_원장_자리가_파일이_아니면_읽기_전에_막는다(tmp_path: Path) -> None:
    """디렉터리를 원장이 없는 것으로 읽으면 잔액을 전액 받아 요청이 나가고 기록은 실패합니다."""
    with pytest.raises(ValueError, match="파일이 아닙니다"):
        Ledger(tmp_path).spent_by("exp-a")
