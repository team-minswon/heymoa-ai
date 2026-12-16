"""한 자리가 실행 하나에서 쓴 것을 셉니다."""

from dataclasses import dataclass
from decimal import Decimal

from heymoa.infrastructure.llm.gateway.usage import GatewayUsage

__all__ = ["Tally"]


@dataclass
class Tally:
    """제품이나 판정자 한쪽의 합계입니다."""

    calls: int = 0
    unreadable_calls: int = 0
    """사용량을 못 읽은 호출입니다. 이 호출의 토큰은 아래 합에 없고 결측입니다.

    추정 값은 같은 실행에서 같은 모델로 값을 매긴 가장 비싼 호출로 세어 `estimated_usd` 에 더합니다.
    """

    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    output_tokens: int = 0
    estimated_usd: Decimal = Decimal(0)
    actual_usd: Decimal = Decimal(0)
    """게이트웨이가 응답에 실은 실비의 합입니다. 추정과 다르면 다른 채로 둡니다."""

    calls_without_actual: int = 0
    """실비가 안 실린 호출입니다. 0 이 아니면 실비 합은 실제보다 작습니다."""

    estimated_without_actual_usd: Decimal = Decimal(0)
    """실비가 안 실린 호출들의 추정 합입니다. 보고서가 실비 합의 빈자리를 이것으로 채웁니다."""

    def add(self, usage: GatewayUsage, usd: Decimal) -> None:
        """읽은 호출 하나를 더합니다."""
        self.calls += 1
        self.input_tokens += usage.input_tokens
        self.cache_read_tokens += usage.cache_read_tokens
        self.cache_write_tokens += usage.cache_write_tokens
        self.reasoning_tokens += usage.reasoning_tokens
        self.output_tokens += usage.output_tokens
        self.estimated_usd += usd

    def add_unreadable(self, usd: Decimal | None) -> None:
        """사용량을 못 읽은 호출 하나를 셉니다. 보수로 매긴 값이 있으면 추정 합에 더합니다."""
        self.calls += 1
        self.unreadable_calls += 1
        self.estimated_usd += usd or Decimal(0)

    def add_actual(self, usd: Decimal | None, *, estimated: Decimal | None = None) -> None:
        """호출 하나의 실비를 더합니다. 안 실렸으면 빠진 호출로 세고 그 호출의 추정을 따로 더합니다."""
        if usd is None:
            self.calls_without_actual += 1
            self.estimated_without_actual_usd += estimated or Decimal(0)
        else:
            self.actual_usd += usd
