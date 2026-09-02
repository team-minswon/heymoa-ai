from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol, cast

from anyio import fail_after
from anyio.lowlevel import checkpoint

from heymoa.application.dto.live.transitions import DurableTransition
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.reports import ShortlistReport


class DeadlineScope(Protocol):
    cancelled_caught: bool


class Deadline(Protocol):
    def __call__(self, seconds: float) -> AbstractContextManager[Any]: ...


@dataclass(slots=True)
class CycleIntent:
    transition: DurableTransition | None = None
    failure: str | None = None
    """durable 상태를 안 바꾸고 지나간 실패입니다.

    **없으면 지표가 그것을 정상으로 셉니다.** 재시도로 넘긴 apply·recovery 실패는 원장에
    아무 흔적을 안 남기므로, 여기 안 실으면 server 장애가 모든 회의에 번져도 실패율이
    안 오릅니다.
    """
    unit_record_failure: str | None = None
    """표준 단위 기록이 실패한 유형입니다.

    **`failure` 에 실을 수 없습니다.** 그 칸은 attempt 의 실패이고, 기록은 부가물이라
    실패해도 apply 결과가 그대로 서야 합니다. 갈라 두지 않으면 색인이 못 쓴 것이
    분류 실패로 집계됩니다.
    """
    shortlist: ShortlistReport | None = None
    """이번 cycle 의 선별 결과입니다. 모델이 답한 뒤에만 채워집니다."""


class CycleRunner:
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
        action: Callable[[CycleIntent], Awaitable[None]],
        intent: CycleIntent | None = None,
    ) -> bool:
        current = intent or CycleIntent()
        scope: DeadlineScope | None = None
        try:
            with self._deadline(self._lane.cycle_deadline_seconds) as raw_scope:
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
                with self._reconciliation_deadline(self._lane.reconciliation_seconds):
                    await self._repository.reconcile_timeout(transition)
        finally:
            await checkpoint()


def plain_deadline(seconds: float) -> AbstractContextManager[Any]:
    return fail_after(seconds)


def shielded_deadline(seconds: float) -> AbstractContextManager[Any]:
    """취소가 와도 이 구간은 끝까지 갑니다. durable 전이를 재생할 때만 씁니다."""
    return fail_after(seconds, shield=True)
