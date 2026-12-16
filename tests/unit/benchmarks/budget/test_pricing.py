from decimal import Decimal
from pathlib import Path

import pytest

from benchmarks.budget.pricing import Pricing, UnknownModelError, load_pricing
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure.llm.gateway.usage import GatewayUsage
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT

MODEL = "test/model"

_SNAPSHOT = """\
as_of: '2026-09-11'
source_url: https://example.test/pricing
models:
  test/model:
    input_per_million: '0.20'
    cached_input_per_million: '0.02'
    output_per_million: '1.20'
    cache_write_per_million: '0.25'
"""


def _write(tmp_path: Path, text: str = _SNAPSHOT) -> Path:
    path = tmp_path / "pricing.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def pricing(tmp_path: Path) -> Pricing:
    return load_pricing(_write(tmp_path))


def test_캐시가_없으면_입력과_출력만_센다(pricing: Pricing) -> None:
    usage = GatewayUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert pricing.cost_of(MODEL, usage) == Decimal("1.40")


def test_절반을_캐시로_읽으면_그_사이다(pricing: Pricing) -> None:
    usage = GatewayUsage(input_tokens=1_000_000, cache_read_tokens=500_000)
    assert pricing.cost_of(MODEL, usage) == Decimal("0.11")


def test_읽지_않을_캐시를_쓰면_캐시가_없는_것보다_비싸다(pricing: Pricing) -> None:
    plain = GatewayUsage(input_tokens=1_000_000)
    writing = GatewayUsage(input_tokens=1_000_000, cache_write_tokens=1_000_000)
    assert pricing.cost_of(MODEL, writing) > pricing.cost_of(MODEL, plain)


def test_게이트웨이와_같은_단가면_추정이_실비와_같다(pricing: Pricing) -> None:
    """2026-09-12 첫 녹음 실행의 호출 하나입니다. 게이트웨이가 실은 `cost` 가 0.00046995 였습니다."""
    usage = GatewayUsage(input_tokens=1194, cache_write_tokens=1191, output_tokens=143)
    assert pricing.cost_of(MODEL, usage) == Decimal("0.00046995")


def test_모르는_모델은_0_이_아니라_실패다(pricing: Pricing) -> None:
    with pytest.raises(UnknownModelError):
        pricing.cost_of("없는/모델", GatewayUsage(input_tokens=1))


def test_단가_파일이_바뀌면_지문이_바뀐다(tmp_path: Path, pricing: Pricing) -> None:
    changed = load_pricing(_write(tmp_path, _SNAPSHOT.replace("'1.20'", "'1.30'")))
    assert changed.fingerprint != pricing.fingerprint


def test_지금_스냅숏이_배포_정책의_모델을_전부_값을_매긴다() -> None:
    """정책의 모델을 바꾸고 단가표를 안 고치면 유료 실행이 띄우기 전에 막힙니다."""
    models = {spec.model for spec in load_policies().call_sites()}
    snapshot = ROOT / load_settings(DEFAULT_SETTINGS).pricing.snapshot
    assert models <= load_pricing(snapshot).rates.keys()
