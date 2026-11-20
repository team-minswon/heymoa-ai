"""걷어낸 구현(`cc263514`)이 교차 리뷰에서 낸 결함 셋을 이름으로 막습니다."""

from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.budget.ledger import Ledger, Role
from benchmarks.budget.meter import Budget, BudgetExhaustedError, Meter
from benchmarks.budget.pricing import ModelRate, Pricing, UnknownModelError
from heymoa.infrastructure.llm.gateway.usage import GatewayUsage

MODEL = "test/model"
ONE_DOLLAR = GatewayUsage(input_tokens=1_000_000)

PRICING = Pricing(
    as_of="2026-09-11",
    source_url="https://example.test/pricing",
    rates={
        MODEL: ModelRate(
            input_per_million=Decimal("1.00"),
            cached_input_per_million=Decimal("0.10"),
            output_per_million=Decimal("2.00"),
            cache_write_per_million=Decimal("1.00"),
        )
    },
    fingerprint="f" * 64,
)


def _meter(tmp_path: Path, cap: str = "1.5", experiment: str = "exp-a") -> Meter:
    budget = Budget(Decimal(cap), PRICING, Ledger(tmp_path / "ledger.jsonl"))
    return Meter(experiment, sequence=1, budget=budget)


def test_실비를_집계에_더한다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal("0.4"))
    assert meter.tallies[Role.PRODUCT].actual_usd == Decimal("0.4")


def test_실비가_있으면_잔액을_실비로_줄인다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal("0.4"))
    assert meter.remaining_usd == Decimal("1.1")


def test_실비로_상한에_닿으면_다음_요청을_막는다(tmp_path: Path) -> None:
    """추정으로는 잔액이 남아도 실제 청구가 상한에 닿았으면 막습니다."""
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal("1.5"))
    with pytest.raises(BudgetExhaustedError):
        meter.require_call(MODEL)


def test_실비가_0이면_추정이_아니라_0으로_잔액을_줄인다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal(0))
    assert meter.remaining_usd == Decimal("1.5")


def test_다시_돌린_실행도_실비로_센_잔액을_받는다(tmp_path: Path) -> None:
    """이번 실행과 원장이 다른 값을 세면 다시 돌릴 때 잔액이 달라집니다."""
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal("0.4"))
    assert _meter(tmp_path).remaining_usd == meter.remaining_usd


def test_실비가_안_온_호출을_센다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert meter.tallies[Role.PRODUCT].calls_without_actual == 1


def test_같은_이름으로_다시_돌리면_잔액만_받는다(tmp_path: Path) -> None:
    _meter(tmp_path).record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert _meter(tmp_path).remaining_usd == Decimal("0.5")


def test_단가표에_없는_모델은_요청_전에_걸린다(tmp_path: Path) -> None:
    with pytest.raises(UnknownModelError):
        _meter(tmp_path).require_call("없는/모델")


def test_모델을_못_읽은_요청도_요청_전에_걸린다(tmp_path: Path) -> None:
    with pytest.raises(UnknownModelError):
        _meter(tmp_path).require_call("")


def test_상한을_넘긴_지출도_원장에_남는다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a") == Decimal("2")


def test_넘긴_액수를_센다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert meter.overspent_usd == Decimal("0.5")


def test_잔액이_없으면_요청_전에_멈춘다(tmp_path: Path) -> None:
    meter = _meter(tmp_path, cap="1")
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    with pytest.raises(BudgetExhaustedError):
        meter.require_call(MODEL)


def test_요청을_막으면_이유를_남긴다(tmp_path: Path) -> None:
    """SDK 가 transport 의 예외를 연결 실패로 감싸서, 실행이 멈춘 이유는 계측이 들고 있어야 합니다."""
    meter = _meter(tmp_path, cap="0")
    with pytest.raises(BudgetExhaustedError):
        meter.require_call(MODEL)
    assert meter.refusal is not None


def test_잔액이_남으면_보낸다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.require_call(MODEL)


def test_다른_실험의_지출은_잔액에_안_든다(tmp_path: Path) -> None:
    _meter(tmp_path, experiment="exp-b").record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert _meter(tmp_path).remaining_usd == Decimal("1.5")


def test_판정자와_제품을_따로_센다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.JUDGE, MODEL, ONE_DOLLAR)
    assert meter.tallies[Role.PRODUCT].estimated_usd == Decimal(0)


def test_판정자_지출도_잔액에서_빠진다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.JUDGE, MODEL, ONE_DOLLAR)
    assert meter.remaining_usd == Decimal("0.5")


def test_사용량을_못_읽은_호출은_결측으로_센다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, None)
    assert meter.tallies[Role.PRODUCT].unreadable_calls == 1


def test_사용량을_못_읽은_호출도_원장에_한_줄을_남긴다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, GatewayUsage(unreadable=True))
    assert '"estimated_usd": null' in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")


def test_과금되지_않는_실행은_토큰만_센다(tmp_path: Path) -> None:
    meter = Meter("exp-a", sequence=1, budget=None)
    meter.record(Role.PRODUCT, "없는/모델", ONE_DOLLAR)
    assert meter.tallies[Role.PRODUCT].input_tokens == 1_000_000


def test_과금되지_않는_실행은_모르는_모델도_막지_않는다() -> None:
    Meter("exp-a", sequence=1, budget=None).require_call("없는/모델")


def test_과금_실행에서_사용량을_못_읽으면_다음_요청을_막는다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, GatewayUsage(unreadable=True))
    with pytest.raises(BudgetExhaustedError):
        meter.require_call(MODEL)


def test_같은_모델로_값을_매긴_호출이_있으면_못_읽은_호출도_보낸다(tmp_path: Path) -> None:
    """게이트웨이가 가끔 사용량 없이 답해도 실행 전체가 멈추지 않습니다."""
    meter = _meter(tmp_path, cap="5")
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.PRODUCT, MODEL, None)
    meter.require_call(MODEL)


def test_못_읽은_호출은_가장_비싼_호출_값으로_잔액에서_뺀다(tmp_path: Path) -> None:
    meter = _meter(tmp_path, cap="5")
    meter.record(Role.PRODUCT, MODEL, GatewayUsage(input_tokens=500_000))
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.JUDGE, MODEL, GatewayUsage(unreadable=True))
    assert meter.remaining_usd == Decimal("2.5")


def test_보수로_매긴_호출은_원장에_값으로_남아_다시_돌려도_막지_않는다(tmp_path: Path) -> None:
    meter = _meter(tmp_path, cap="5")
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.PRODUCT, MODEL, None)
    _meter(tmp_path, cap="5").require_call(MODEL)


def test_넘긴_액수는_원장_합에서_상한을_뺀_값이다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    meter.record(Role.JUDGE, MODEL, ONE_DOLLAR)
    spent = Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a")
    assert meter.overspent_usd == spent - Decimal("1.5")


def test_값을_못_매긴_호출이_원장에_있으면_다시_돌려도_막는다(tmp_path: Path) -> None:
    _meter(tmp_path).record(Role.PRODUCT, MODEL, None)
    with pytest.raises(BudgetExhaustedError):
        _meter(tmp_path).require_call(MODEL)


def test_실비가_안_온_호출의_추정을_따로_센다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR, actual_usd=Decimal("0.5"))
    meter.record(Role.PRODUCT, MODEL, ONE_DOLLAR)
    assert meter.tallies[Role.PRODUCT].estimated_without_actual_usd == Decimal("1")


def test_원장에_쓸_수_없으면_계측을_만들_때_막는다(tmp_path: Path) -> None:
    """요청 뒤에야 쓰기가 실패하면 쓴 값이 원장에 안 남아 다시 돌릴 때 잔액이 되살아납니다."""
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    budget = Budget(Decimal("1"), PRICING, Ledger(blocker / "ledger.jsonl"))
    with pytest.raises(ValueError, match="원장에 쓸 수 없습니다"):
        Meter("exp-a", sequence=1, budget=budget)
