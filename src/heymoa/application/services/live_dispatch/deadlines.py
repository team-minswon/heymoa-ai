"""cycle 하나를 마감 안에서 돌리고, 마감에 걸리면 진행 중이던 durable 전이를 재생합니다."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol, cast

from anyio import fail_after
from anyio.lowlevel import checkpoint

from heymoa.application.dto.live.transitions import DurableTransition
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.policies.runtime import LiveLanePolicy

__all__ = [
    "CycleRunner",
    "Deadline",
    "InFlightTransition",
    "plain_deadline",
    "shielded_deadline",
]


class DeadlineScope(Protocol):
    cancelled_caught: bool


class Deadline(Protocol):
    def __call__(self, seconds: float) -> AbstractContextManager[Any]: ...


@dataclass(slots=True)
class InFlightTransition:
    """지금 원장에 쓰려는 durable 전이입니다. **cycle 이 마감에 걸리면 이것을 재생합니다.**

    반환값으로는 못 넘깁니다. 마감은 단계 한가운데서 오고, 그때 어느 전이가 진행 중이었는지를
    알아야 원장이 "시도 중" 으로 남지 않습니다. 그래서 이 하나만 단계가 갱신하는 레지스터로
    두고, 나머지 결과는 전부 반환값입니다.
    """

    current: DurableTransition | None = None


class CycleRunner:
    """action 하나를 cycle 마감 안에서 돌립니다.

    마감에 걸리면 `in_flight.current` 를 재생 마감 안에서 원장에 반영하고 `False` 를
    돌려줍니다. 마감이 아닌 예외는 그대로 올립니다.
    """

    def __init__(
        self,
        repository: LiveProgressRepository,
        deadline: Deadline,
        reconciliation_deadline: Deadline,
        lane: LiveLanePolicy,
    ) -> None:
        self._repository = repository
        self._deadline = deadline
        self._reconciliation_deadline = reconciliation_deadline
        self._lane = lane

    async def run(
        self,
        action: Callable[[InFlightTransition], Awaitable[None]],
        in_flight: InFlightTransition,
    ) -> bool:
        """Args:
            action: 마감 안에서 돌릴 일. 진행 중인 전이를 `in_flight.current` 에 적어 둡니다.
            in_flight: 시작 시점의 전이. 첫 단계가 마감에 걸려도 재생할 것이 있게 채워 옵니다.

        Returns:
            마감 안에 끝났으면 `True`, 마감에 걸려 전이를 재생했으면 `False`.
        """
        scope: DeadlineScope | None = None
        try:
            with self._deadline(self._lane.cycle_deadline_seconds) as raw_scope:
                scope = cast(DeadlineScope, raw_scope)
                await action(in_flight)
        except TimeoutError:
            if scope is None or not scope.cancelled_caught:
                raise
            await self._reconcile(in_flight.current)
            return False
        return True

    async def _reconcile(self, transition: DurableTransition | None) -> None:
        try:
            if transition is not None:
                with self._reconciliation_deadline(self._lane.reconciliation_seconds):
                    await self._repository.reconcile_timeout(transition)
        finally:
            await checkpoint()


def plain_deadline(seconds: float) -> AbstractContextManager[Any]:
    return fail_after(seconds)


def shielded_deadline(seconds: float) -> AbstractContextManager[Any]:
    """취소가 와도 이 구간은 끝까지 갑니다. durable 전이를 재생할 때만 씁니다."""
    return fail_after(seconds, shield=True)
