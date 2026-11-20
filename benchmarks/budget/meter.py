"""실행 하나가 부른 모델 호출을 세고, 과금되는 실행이면 요청 전에 막습니다.

**요청을 보내기 전에 봅니다.** 응답을 받은 뒤에 알면 이미 청구됐고, SDK 가 그 예외를 연결
실패로 감싸 같은 유료 요청을 다시 냅니다.

**잔액은 원장에서 받습니다.** 실행마다 상한을 새로 받으면 같은 실험을 다시 돌릴 때마다 상한이
통째로 되살아납니다.
"""

from dataclasses import dataclass
from decimal import Decimal

from benchmarks.budget.ledger import Ledger, LedgerEntry, Role
from benchmarks.budget.pricing import Pricing, UnknownModelError
from benchmarks.budget.tally import Tally
from heymoa.infrastructure.llm.gateway.usage import GatewayUsage

__all__ = ["Budget", "BudgetExhaustedError", "Meter"]


class BudgetExhaustedError(RuntimeError):
    """그 실험 이름의 잔액이 없습니다. 요청을 보내기 전에 올립니다."""


# 과금 조건은 계측을 만들 때만 쓰여 계측과 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class Budget:
    """과금되는 실행의 조건입니다. 재생처럼 과금되지 않는 실행에는 없습니다."""

    cap_usd: Decimal
    """그 실험 이름이 원장 전체에서 쓸 수 있는 USD 입니다. 호출마다 실비로 세고, 실비가 없으면 추정으로 셉니다.

    실행 하나의 상한이 아닙니다.
    """

    pricing: Pricing
    ledger: Ledger


class Meter:
    """실행 하나의 계측입니다."""

    def __init__(self, experiment: str, sequence: int, budget: Budget | None) -> None:
        self._experiment = experiment
        self._sequence = sequence
        self._budget = budget
        if budget is not None:
            budget.ledger.require_writable()
        self._spent_before = (
            budget.ledger.spent_by(experiment) if budget is not None else Decimal(0)
        )
        self.tallies = {role: Tally() for role in Role}
        # 모델마다 이 실행에서 값을 매긴 가장 비싼 호출입니다. 사용량을 못 읽은 호출을 이 값으로 셉니다.
        self._dearest: dict[str, Decimal] = {}
        # 요청을 막은 이유입니다. SDK 가 transport 의 예외를 연결 실패로 감싸 원인이 사라져서,
        # 실행이 멈춘 이유를 기록에 남기려면 여기서 들고 있어야 합니다.
        self.refusal: str | None = None
        if budget is not None and budget.ledger.has_unpriced(experiment):
            self.refusal = f"{experiment} 의 원장에 값을 못 매긴 호출이 있어 잔액을 셀 수 없습니다"

    @property
    def is_billed(self) -> bool:
        """과금되는 실행인가입니다."""
        return self._budget is not None

    @property
    def remaining_usd(self) -> Decimal | None:
        """아직 쓸 수 있는 값입니다. 과금되지 않는 실행은 해당 없음입니다."""
        if self._budget is None:
            return None
        return self._budget.cap_usd - self._spent_before - self._spent_now

    @property
    def overspent_usd(self) -> Decimal:
        """상한을 넘긴 값입니다. 동시에 나간 호출이 각자 잔액을 보고 나가면 생깁니다."""
        remaining = self.remaining_usd
        return -remaining if remaining is not None and remaining < 0 else Decimal(0)

    def require_call(self, model: str) -> None:
        """이 모델로 요청을 보내도 되는지 봅니다. 과금되지 않는 실행은 막지 않습니다.

        Raises:
            UnknownModelError: 단가표에 없는 모델입니다. 값을 못 매기는 요청은 안 보냅니다.
            BudgetExhaustedError: 그 실험 이름의 잔액이 없거나, 같은 모델로 값을 매긴 호출이 없는데
                앞 응답의 사용량을 못 읽어 잔액을 셀 수 없습니다.
        """
        if self._budget is None:
            return
        try:
            self._budget.pricing.require_rate(model)
        except UnknownModelError as error:
            self.refusal = str(error)
            raise
        if self.refusal is not None:
            raise BudgetExhaustedError(self.refusal)
        remaining = self.remaining_usd
        if remaining is not None and remaining <= 0:
            self.refusal = f"{self._experiment} 의 상한 {self._budget.cap_usd} USD 를 다 썼습니다"
            raise BudgetExhaustedError(self.refusal)

    def record(
        self,
        role: Role,
        model: str,
        usage: GatewayUsage | None,
        *,
        actual_usd: Decimal | None = None,
    ) -> None:
        """응답 하나를 셉니다. 과금되는 실행이면 원장에 한 줄을 적습니다.

        Args:
            actual_usd: 게이트웨이가 응답에 실은 실비입니다. 있으면 잔액을 추정 대신 이 값으로 줄입니다.
        """
        tally = self.tallies[role]
        usd: Decimal | None = None
        if usage is None or usage.unreadable:
            usd = self._dearest.get(model) if self._budget is not None else None
            tally.add_unreadable(usd)
            usage = None
            if self._budget is not None and usd is None:
                # 값을 매길 근거가 없는 호출은 잔액을 안 줄여서, 이어서 보내면 상한이 막지 못합니다.
                self.refusal = f"{self._experiment} 의 응답 사용량을 못 읽어 잔액을 셀 수 없습니다"
        else:
            usd = self._budget.pricing.cost_of(model, usage) if self._budget else Decimal(0)
            tally.add(usage, usd)
            self._dearest[model] = max(usd, self._dearest.get(model, usd))
        tally.add_actual(actual_usd, estimated=usd)
        if self._budget is not None:
            self._budget.ledger.append(self._entry(role, model, usage, usd, actual_usd))

    @property
    def _spent_now(self) -> Decimal:
        return sum(
            (t.actual_usd + t.estimated_without_actual_usd for t in self.tallies.values()),
            Decimal(0),
        )

    def _entry(
        self,
        role: Role,
        model: str,
        usage: GatewayUsage | None,
        usd: Decimal | None,
        actual_usd: Decimal | None,
    ) -> LedgerEntry:
        counted = usage or GatewayUsage()
        return LedgerEntry(
            experiment=self._experiment,
            sequence=self._sequence,
            role=role,
            model=model,
            input_tokens=counted.input_tokens,
            cache_read_tokens=counted.cache_read_tokens,
            cache_write_tokens=counted.cache_write_tokens,
            reasoning_tokens=counted.reasoning_tokens,
            output_tokens=counted.output_tokens,
            estimated_usd=usd,
            actual_usd=actual_usd,
        )
