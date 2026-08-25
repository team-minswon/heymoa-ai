from sqlalchemy.ext.asyncio import AsyncSession

from heymoa.application.dto.live_transitions import (
    BoundaryTransition,
    DurableTransition,
    LaneBlockTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.infrastructure.persistence.live_context.reconciliation.attempts import (
    prepared,
    retry,
    terminal,
    unknown,
)
from heymoa.infrastructure.persistence.live_context.reconciliation.progress import (
    boundary,
    lane_block,
)

__all__ = ["reconcile"]


async def reconcile(session: AsyncSession, transition: DurableTransition) -> None:
    if isinstance(transition, BoundaryTransition):
        await boundary(session, transition)
    elif isinstance(transition, RetryFailureTransition):
        await retry(session, transition.attempt)
    elif isinstance(transition, PreparedTransition):
        await prepared(session, transition)
    elif isinstance(transition, LaneBlockTransition):
        await lane_block(session, transition)
    elif isinstance(transition, UnknownTransition):
        await unknown(session, transition)
    elif isinstance(transition, TerminalTransition):
        await terminal(session, transition)
