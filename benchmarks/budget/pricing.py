"""토큰을 돈으로 바꿉니다.

**네 항입니다.** 캐시 읽은 만큼을 입력에서 빼고, 읽기는 캐시 단가로, 쓰기는 입력의 배수로,
거기에 출력을 더합니다. 한 항으로 뭉개면 캐시가 얼마나 걸렸는지가 비용에서 사라지고, 그러면
프롬프트를 바꾼 조건이 왜 비싸졌는지 말할 수 없습니다.
"""

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

from heymoa.infrastructure.llm.usage import GatewayUsage

__all__ = ["SNAPSHOT", "ModelRate", "Pricing", "UnknownModelError", "load_pricing"]

SNAPSHOT = Path(__file__).with_name("pricing-snapshot-2026-08-26.yaml")
"""지금 쓰는 단가 스냅숏입니다. 새로 확인하면 파일을 더하고 이 줄을 옮깁니다 — 옆에 있는
것 중 최신을 자동으로 고르면 사람이 확인하지 않은 값으로 과금됩니다."""

_PER_MILLION = Decimal(1_000_000)


class UnknownModelError(LookupError):
    """단가표에 없는 모델입니다. **0 으로 세지 않습니다** — 공짜로 보이는 실험이 생깁니다."""


@dataclass(frozen=True, slots=True)
class ModelRate:
    """모델 하나의 백만 토큰당 단가입니다."""

    input_per_million: Decimal
    cached_input_per_million: Decimal
    output_per_million: Decimal
    cache_write_multiplier: Decimal

    def cost_of(self, usage: GatewayUsage) -> Decimal:
        """호출 하나의 값입니다.

        캐시 읽기는 입력에 포함돼 오므로 빼고 셉니다. 캐시 쓰기는 그와 별도로 청구하는
        공급자가 있어 따로 더합니다 — 안 쓰는 공급자는 0 이라 더해도 같습니다.
        """
        fresh = max(0, usage.input_tokens - usage.cache_read_tokens)
        return (
            Decimal(fresh) * self.input_per_million
            + Decimal(usage.cache_read_tokens) * self.cached_input_per_million
            + Decimal(usage.cache_write_tokens)
            * self.input_per_million
            * self.cache_write_multiplier
            + Decimal(usage.output_tokens) * self.output_per_million
        ) / _PER_MILLION


@dataclass(frozen=True, slots=True)
class Pricing:
    """확인한 날짜에 동결한 단가표입니다."""

    as_of: str
    source_url: str
    currency: str
    rates: dict[str, ModelRate]
    fingerprint: str
    """단가 파일이 무엇이었는지입니다. 실험 기록이 이 값으로 어느 단가표를 썼는지 답합니다."""

    def require_rate(self, model: str) -> None:
        """그 모델의 단가가 표에 있는지입니다.

        Raises:
            UnknownModelError: 단가표에 없는 모델입니다.
        """
        if model not in self.rates:
            raise UnknownModelError(f"{model} 의 단가가 {self.as_of} 표에 없습니다")

    def cost_of(self, model: str, usage: GatewayUsage) -> Decimal:
        """그 모델로 부른 호출의 값입니다.

        Raises:
            UnknownModelError: 단가표에 없는 모델입니다.
        """
        self.require_rate(model)
        return self.rates[model].cost_of(usage)


def load_pricing(path: Path) -> Pricing:
    """단가 스냅숏을 읽습니다."""
    raw = path.read_bytes()
    body = yaml.safe_load(raw.decode("utf-8"))
    return Pricing(
        as_of=body["as_of"],
        source_url=body["source_url"],
        currency=body["currency"],
        rates={
            name: ModelRate(
                input_per_million=Decimal(rate["input_per_million"]),
                cached_input_per_million=Decimal(rate["cached_input_per_million"]),
                output_per_million=Decimal(rate["output_per_million"]),
                cache_write_multiplier=Decimal(rate["cache_write_multiplier"]),
            )
            for name, rate in body["models"].items()
        },
        fingerprint=hashlib.sha256(raw).hexdigest(),
    )
