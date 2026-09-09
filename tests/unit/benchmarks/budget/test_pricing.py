from decimal import Decimal

import pytest

from benchmarks.budget.pricing import UnknownModelError, load_pricing
from heymoa.infrastructure.llm.usage import GatewayUsage
from tests.paths import ROOT

SNAPSHOT = ROOT / "benchmarks" / "budget" / "pricing-snapshot-2026-08-26.yaml"
PRICING = load_pricing(SNAPSHOT)
MODEL = "openai/gpt-5.6-luna"


def test_캐시가_없으면_입력과_출력만_센다() -> None:
    usage = GatewayUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert PRICING.cost_of(MODEL, usage) == Decimal("1.40")


def test_캐시로_읽은_만큼은_싸다() -> None:
    usage = GatewayUsage(input_tokens=1_000_000, cache_read_tokens=1_000_000)
    assert PRICING.cost_of(MODEL, usage) == Decimal("0.02")


def test_절반을_캐시로_읽으면_그_사이다() -> None:
    usage = GatewayUsage(input_tokens=1_000_000, cache_read_tokens=500_000)
    assert PRICING.cost_of(MODEL, usage) == Decimal("0.11")


def test_읽지_않을_캐시를_쓰면_캐시가_없는_것보다_비싸다() -> None:
    plain = GatewayUsage(input_tokens=1_000_000)
    writing = GatewayUsage(input_tokens=1_000_000, cache_write_tokens=1_000_000)
    assert PRICING.cost_of(MODEL, writing) > PRICING.cost_of(MODEL, plain)


def test_모르는_모델은_0_이_아니라_실패다() -> None:
    with pytest.raises(UnknownModelError):
        PRICING.cost_of("없는/모델", GatewayUsage(input_tokens=1))


def test_확인한_날짜를_들고_있다() -> None:
    assert PRICING.as_of == "2026-08-26"


def test_단가표의_판이_기록에_남는다() -> None:
    assert len(PRICING.fingerprint) == 64
