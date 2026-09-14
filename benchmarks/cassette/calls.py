"""모델 호출을 어디로 보내나입니다. 녹음·재생·실황 중 하나를 실행 입구에서 한 번 고릅니다.

**모드로 가르는 곳을 여기 하나로 둡니다.** 부르는 쪽이 모드마다 transport·예산·녹음 여부를 따로 가르면
모드 하나를 더할 때 흩어진 분기를 다 찾아야 합니다. 부르는 쪽은 고른 전략의 메서드만 부릅니다.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import httpx

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.store import Cassette, Mode
from benchmarks.cassette.transport import Gateway, Touched, build_cassette_transport

__all__ = ["LiveCalls", "ModelCalls", "RecordedCalls", "ReplayedCalls", "calls_for"]


class ModelCalls(ABC):
    """모델 호출 전략 하나입니다."""

    @property
    @abstractmethod
    def mode(self) -> Mode:
        """기록에 남길 모드 이름입니다."""

    @abstractmethod
    def build_transport(
        self, cassette: Cassette, touched: Touched, *, meter: Meter, role: Role
    ) -> httpx.AsyncBaseTransport:
        """이 전략으로 호출을 보내는 transport 입니다."""

    @abstractmethod
    def require_budget(self, recordings: Path, budget: Budget | None) -> Budget | None:
        """이 전략이 쓸 예산입니다. 과금되지 않으면 해당 없음입니다.

        Args:
            recordings: 이 실행이 녹음을 읽거나 쓰는 폴더입니다.

        Raises:
            ValueError: 게이트웨이로 나가는데 예산이 없거나, 재생할 녹음이 없습니다.
        """


@dataclass(frozen=True, slots=True)
class _GatewayCalls(ModelCalls, ABC):
    gateway: Gateway

    def build_transport(
        self, cassette: Cassette, touched: Touched, *, meter: Meter, role: Role
    ) -> httpx.AsyncBaseTransport:
        return build_cassette_transport(
            self.mode, cassette, self.gateway(), touched, meter=meter, role=role
        )

    def require_budget(self, recordings: Path, budget: Budget | None) -> Budget | None:
        if budget is None:
            raise ValueError("모델을 부르는 실행은 예산이 있어야 합니다")
        return budget


@dataclass(frozen=True, slots=True)
class RecordedCalls(_GatewayCalls):
    """게이트웨이로 부르고 응답을 녹음합니다. 과금됩니다."""

    @property
    def mode(self) -> Mode:
        return Mode.RECORD


@dataclass(frozen=True, slots=True)
class LiveCalls(_GatewayCalls):
    """게이트웨이로 부르고 녹음하지 않습니다. 같은 입력을 다시 불러 잡음을 잴 때 씁니다."""

    @property
    def mode(self) -> Mode:
        return Mode.LIVE


@dataclass(frozen=True, slots=True)
class ReplayedCalls(ModelCalls):
    """녹음에서만 답합니다. 게이트웨이를 만들지 않아 과금되지 않습니다."""

    @property
    def mode(self) -> Mode:
        return Mode.REPLAY

    def build_transport(
        self, cassette: Cassette, touched: Touched, *, meter: Meter, role: Role
    ) -> httpx.AsyncBaseTransport:
        return build_cassette_transport(self.mode, cassette, None, touched, meter=meter, role=role)

    def require_budget(self, recordings: Path, budget: Budget | None) -> Budget | None:
        if not recordings.is_dir():
            raise ValueError(f"재생할 녹음이 없습니다: {recordings}. 먼저 녹음으로 돌립니다")
        return None


def calls_for(mode: Mode, gateway: Gateway) -> ModelCalls:
    """모드 이름으로 전략을 고릅니다. 모드를 인자로 받던 입구가 한 번 부릅니다."""
    if mode is Mode.REPLAY:
        return ReplayedCalls()
    return RecordedCalls(gateway) if mode is Mode.RECORD else LiveCalls(gateway)
