from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol, cast

from anyio import fail_after
from anyio.lowlevel import checkpoint

from heymoa.application.dto.live_transitions import DurableTransition
from heymoa.application.interfaces.live.progress import LiveProgressRepository

DEADLINE_SECONDS = 8.0
RECONCILIATION_SECONDS = 1.0


class DeadlineScope(Protocol):
    cancelled_caught: bool


class Deadline(Protocol):
    def __call__(self, seconds: float) -> AbstractContextManager[Any]: ...


@dataclass(slots=True)
class CycleIntent:
    transition: DurableTransition | None = None


class CycleRunner:
    def __init__(
        self,
        repository: LiveProgressRepository,
        deadline: Deadline,
        reconciliation_deadline: Deadline,
    ) -> None:
        self._repository = repository
        self._deadline = deadline
        self._reconciliation_deadline = reconciliation_deadline

    async def run(
        self,
        action: Callable[[CycleIntent], Awaitable[None]],
        intent: CycleIntent | None = None,
    ) -> bool:
        current = intent or CycleIntent()
        scope: DeadlineScope | None = None
        try:
            with self._deadline(DEADLINE_SECONDS) as raw_scope:
                scope = cast(DeadlineScope, raw_scope)
                await action(current)
        except TimeoutError:
            if scope is None or not scope.cancelled_caught:
                raise
            await self._reconcile(current.transition)
            return False
        return True

    async def _reconcile(self, transition: DurableTransition | None) -> None:
        try:
            if transition is not None:
                with self._reconciliation_deadline(RECONCILIATION_SECONDS):
                    await self._repository.reconcile_timeout(transition)
        finally:
            await checkpoint()


def plain_deadline(seconds: float) -> AbstractContextManager[Any]:
    return fail_after(seconds)


def shielded_deadline(seconds: float) -> AbstractContextManager[Any]:
    """취소가 와도 이 구간은 끝까지 갑니다. durable 전이를 재생할 때만 씁니다."""
    return fail_after(seconds, shield=True)
