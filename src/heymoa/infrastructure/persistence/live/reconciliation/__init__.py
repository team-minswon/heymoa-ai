from sqlalchemy.ext.asyncio import AsyncSession

from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    DurableTransition,
    LaneBlockTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.infrastructure.persistence.live.reconciliation.attempts import (
    reconcile_prepared,
    reconcile_retry,
    reconcile_terminal,
    reconcile_unknown,
)
from heymoa.infrastructure.persistence.live.reconciliation.progress import (
    reconcile_boundary,
    reconcile_lane_block,
)

__all__ = ["reconcile"]


async def reconcile(session: AsyncSession, transition: DurableTransition) -> None:
    if isinstance(transition, BoundaryTransition):
        await reconcile_boundary(session, transition)
    elif isinstance(transition, RetryFailureTransition):
        await reconcile_retry(session, transition.attempt)
    elif isinstance(transition, PreparedTransition):
        await reconcile_prepared(session, transition)
    elif isinstance(transition, LaneBlockTransition):
        await reconcile_lane_block(session, transition)
    elif isinstance(transition, UnknownTransition):
        await reconcile_unknown(session, transition)
    elif isinstance(transition, TerminalTransition):
        await reconcile_terminal(session, transition)
