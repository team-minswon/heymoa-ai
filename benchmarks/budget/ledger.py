"""유료 실행을 상한 안에 둡니다.

**예약이 먼저입니다.** 다 쓰고 나서 세면 넘긴 것을 알았을 때는 이미 청구된 뒤입니다. 실험이
첫 호출을 내기 전에 자리를 잡고, 그 자리가 없으면 안 띄웁니다.
"""

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

__all__ = ["BudgetExceededError", "BudgetLedger", "Reservation"]


class BudgetExceededError(RuntimeError):
    """승인한 한도를 넘습니다."""


@dataclass(frozen=True, slots=True)
class Reservation:
    """실험 하나가 잡은 자리입니다."""

    experiment_name: str
    max_usd: Decimal


@dataclass
class BudgetLedger:
    """사람이 승인한 총액과 실험 횟수를 지킵니다."""

    total_usd: Decimal
    max_experiments: int
    reservations: dict[str, Decimal] = field(default_factory=dict)
    spent: dict[str, Decimal] = field(default_factory=dict)

    @property
    def reserved_usd(self) -> Decimal:
        return sum(self.reservations.values(), Decimal(0))

    @property
    def spent_usd(self) -> Decimal:
        return sum(self.spent.values(), Decimal(0))

    def reserve(self, experiment_name: str, max_usd: Decimal) -> Reservation:
        """실험 하나의 자리를 잡습니다.

        같은 실험을 같은 상한으로 다시 잡는 것은 통과입니다. 재실행이 흔하고, 그때마다 자리가
        늘면 상한이 뜻을 잃습니다. 상한을 바꾸면 거절합니다 — 돌려 보고 나서 늘리는 것이
        판정 기준을 무르는 자리입니다.

        Raises:
            BudgetExceededError: 실험 횟수나 총액을 넘습니다.
            ValueError: 상한이 0 이하이거나 이미 다른 값으로 잡혀 있습니다.
        """
        if max_usd <= 0:
            raise ValueError("실험 상한은 0 보다 커야 합니다")
        held = self.reservations.get(experiment_name)
        if held is not None:
            if held != max_usd:
                raise ValueError(
                    f"{experiment_name} 은 이미 {held} USD 로 잡혀 있습니다. 실행 뒤에 바꾸지 않습니다"
                )
            return Reservation(experiment_name, held)
        if len(self.reservations) >= self.max_experiments:
            raise BudgetExceededError(f"유료 실험은 최대 {self.max_experiments} 회입니다")
        if self.reserved_usd + max_usd > self.total_usd:
            raise BudgetExceededError(
                f"예약 합계가 승인 총액 {self.total_usd} USD 를 넘습니다: "
                f"{self.reserved_usd} + {max_usd}"
            )
        self.reservations[experiment_name] = max_usd
        return Reservation(experiment_name, max_usd)

    def record(self, experiment_name: str, usd: Decimal) -> None:
        """실제로 쓴 값을 더합니다.

        **넘겼어도 적습니다.** 이미 청구된 것은 사실이고, 적기를 거절하면 다음 실행이 남은
        예산을 실제보다 많다고 봅니다. 넘기지 않게 막는 것은 호출 전에 보는 `Meter` 입니다.

        Raises:
            BudgetExceededError: 자리를 안 잡은 실험입니다.
        """
        held = self.reservations.get(experiment_name)
        if held is None:
            raise BudgetExceededError(f"{experiment_name} 은 자리를 안 잡았습니다")
        self.spent[experiment_name] = self.spent.get(experiment_name, Decimal(0)) + usd

    def remaining(self, experiment_name: str) -> Decimal:
        """그 실험이 아직 쓸 수 있는 값입니다. 다 썼으면 0 입니다.

        재실행이 흔한데 예약은 이름당 하나라, 이 값을 안 보면 두 번째 실행이 상한을 통째로
        다시 받습니다.
        """
        held = self.reservations.get(experiment_name, Decimal(0))
        return max(Decimal(0), held - self.spent.get(experiment_name, Decimal(0)))

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "total_usd": str(self.total_usd),
                    "max_experiments": self.max_experiments,
                    "reservations": {name: str(v) for name, v in sorted(self.reservations.items())},
                    "spent": {name: str(v) for name, v in sorted(self.spent.items())},
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    @classmethod
    def read(cls, path: Path, *, total_usd: Decimal, max_experiments: int) -> "BudgetLedger":
        """원장을 되읽습니다. 없으면 빈 원장입니다."""
        if not path.is_file():
            return cls(total_usd=total_usd, max_experiments=max_experiments)
        saved = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            total_usd=total_usd,
            max_experiments=max_experiments,
            reservations={name: Decimal(v) for name, v in saved["reservations"].items()},
            spent={name: Decimal(v) for name, v in saved["spent"].items()},
        )
