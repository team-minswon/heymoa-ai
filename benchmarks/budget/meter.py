"""이번 실험이 부른 모델 호출을 세고 값을 매깁니다.

**호출 전에 봅니다.** 다 쓰고 나서 세면 넘긴 것을 알았을 때는 이미 청구된 뒤입니다. 원장이
자리를 잡고, 여기가 그 자리를 실제로 지킵니다.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from benchmarks.budget.ledger import BudgetExceededError
from benchmarks.budget.pricing import Pricing, UnknownModelError
from heymoa.infrastructure.llm.usage import GatewayUsage

__all__ = ["Meter"]


@dataclass
class Meter:
    """실험 하나가 쓴 토큰과 값입니다."""

    pricing: Pricing
    cap_usd: Decimal | None = None
    """넘으면 다음 호출을 막습니다. 비면 과금되지 않는 모드라 막을 것이 없습니다."""

    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    output_tokens: int = 0
    spent_usd: Decimal = Decimal(0)
    calls: int = 0
    unreadable_calls: int = 0
    """토큰이 놓인 자리에 아는 이름이 없던 호출입니다. 이 값이 크면 비용은 아래로 틀립니다."""

    unpriced_models: set[str] = field(default_factory=set)
    """단가표에 없어 값을 못 매긴 모델입니다. 유료 실행에서는 여기 들어오기 전에 막힙니다."""

    def require_call(self, model: str) -> None:
        """이 모델로 다음 호출을 낼 수 있는지입니다.

        **응답을 받기 전에 봅니다.** 받고 나서 값을 못 매기는 것을 알면 이미 청구된 뒤이고,
        SDK 가 그 예외를 연결 실패로 감싸 같은 유료 요청을 다시 냅니다.

        Raises:
            BudgetExceededError: 이미 상한을 채웠습니다.
            UnknownModelError: 유료 실행인데 단가표에 없는 모델입니다.
        """
        if self.cap_usd is None:
            return
        if not model:
            raise UnknownModelError(
                "요청에서 모델을 못 읽었습니다. 값을 못 매기는 호출은 안 냅니다"
            )
        self.pricing.require_rate(model)
        self.require_call_room()

    def require_call_room(self) -> None:
        """남은 값이 있는지입니다.

        Raises:
            BudgetExceededError: 이미 상한을 채웠습니다.
        """
        if self.cap_usd is not None and self.spent_usd >= self.cap_usd:
            raise BudgetExceededError(
                f"상한 {self.cap_usd} USD 를 채웠습니다: {self.spent_usd}. 다음 호출을 막습니다"
            )

    def record(self, model: str, usage: GatewayUsage) -> None:
        """호출 하나를 셉니다.

        Raises:
            UnknownModelError: 유료 실행인데 단가표에 없는 모델입니다.
        """
        self.calls += 1
        self.input_tokens += usage.input_tokens
        self.cache_read_tokens += usage.cache_read_tokens
        self.cache_write_tokens += usage.cache_write_tokens
        self.reasoning_tokens += usage.reasoning_tokens
        self.output_tokens += usage.output_tokens
        if usage.unreadable:
            self.unreadable_calls += 1
        try:
            self.spent_usd += self.pricing.cost_of(model, usage)
        except UnknownModelError:
            if self.cap_usd is not None:
                raise
            self.unpriced_models.add(model)

    @property
    def is_priced(self) -> bool:
        """센 것 전부에 값을 매겼나입니다. 아니면 추정치를 비용으로 적지 않습니다."""
        return not self.unpriced_models
