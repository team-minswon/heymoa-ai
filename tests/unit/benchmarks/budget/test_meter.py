from decimal import Decimal

import pytest

from benchmarks.budget.ledger import BudgetExceededError
from benchmarks.budget.meter import Meter
from benchmarks.budget.pricing import SNAPSHOT, UnknownModelError, load_pricing
from heymoa.infrastructure.llm.usage import GatewayUsage

PRICING = load_pricing(SNAPSHOT)
MODEL = "openai/gpt-5.6-luna"
MILLION = GatewayUsage(input_tokens=1_000_000)


def _blocks(meter: Meter, *, model: str = MODEL) -> bool:
    """다음 호출이 막히나입니다."""
    try:
        meter.require_call(model)
    except (BudgetExceededError, UnknownModelError):
        return True
    return False


def test_쓴_만큼_값이_오른다() -> None:
    meter = Meter(PRICING)
    meter.record(MODEL, MILLION)
    assert meter.spent_usd == Decimal("0.20")


def test_상한을_채우면_다음_호출을_막는다() -> None:
    meter = Meter(PRICING, cap_usd=Decimal("0.10"))
    meter.record(MODEL, MILLION)
    assert _blocks(meter)


def test_상한_안이면_통과한다() -> None:
    meter = Meter(PRICING, cap_usd=Decimal("1.00"))
    meter.record(MODEL, MILLION)
    assert not _blocks(meter)


def test_상한이_없으면_막지_않는다() -> None:
    meter = Meter(PRICING)
    meter.record(MODEL, MILLION)
    assert not _blocks(meter)


def test_유료인데_단가를_모르면_요청_전에_막는다() -> None:
    """받고 나서 알면 이미 청구된 뒤이고, SDK 가 그 예외를 연결 실패로 감싸 다시 냅니다."""
    meter = Meter(PRICING, cap_usd=Decimal("1.00"))
    with pytest.raises(UnknownModelError):
        meter.require_call("없는/모델")


def test_무료면_단가를_몰라도_토큰은_센다() -> None:
    meter = Meter(PRICING)
    meter.record("없는/모델", MILLION)
    assert meter.input_tokens == 1_000_000


def test_단가를_모르면_값을_매긴_것으로_치지_않는다() -> None:
    meter = Meter(PRICING)
    meter.record("없는/모델", MILLION)
    assert not meter.is_priced


def test_토큰을_못_읽은_호출을_따로_센다() -> None:
    meter = Meter(PRICING)
    meter.record(MODEL, GatewayUsage(unreadable=True))
    assert meter.unreadable_calls == 1


def test_상한이_없으면_단가를_몰라도_안_막는다() -> None:
    """무료 실행은 값을 안 매겨도 됩니다. 막을 돈이 없습니다."""
    assert not _blocks(Meter(PRICING), model="없는/모델")
