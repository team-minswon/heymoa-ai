from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heymoa.application.dto.live_dispatch import PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.live_context.rows import (
    LiveContextAttemptRow,
    LiveContextProgressRow,
)


async def lock_ledger(
    session: AsyncSession, attempt: PreparedAttempt
) -> tuple[LiveContextAttemptRow, LiveContextProgressRow]:
    attempt_row = await session.scalar(
        select(LiveContextAttemptRow)
        .where(LiveContextAttemptRow.run_key == str(attempt.run_key))
        .with_for_update()
    )
    if attempt_row is None or attempt_row.note_id != str(attempt.note_id):
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    progress_row = await session.scalar(
        select(LiveContextProgressRow)
        .where(LiveContextProgressRow.note_id == str(attempt.note_id))
        .with_for_update()
    )
    if progress_row is None:
        raise ValueError("저장된 진행 상태를 찾을 수 없습니다")
    return attempt_row, progress_row


async def lock_attempt(session: AsyncSession, run_key: Tsid) -> LiveContextAttemptRow | None:
    return cast(
        LiveContextAttemptRow | None,
        await session.scalar(
            select(LiveContextAttemptRow)
            .where(LiveContextAttemptRow.run_key == str(run_key))
            .with_for_update()
        ),
    )
