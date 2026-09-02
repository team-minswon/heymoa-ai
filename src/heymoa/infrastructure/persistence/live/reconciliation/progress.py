from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heymoa.application.dto.live.transitions import BoundaryTransition, LaneBlockTransition
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.live.rows import LiveContextProgressRecord


async def reconcile_boundary(session: AsyncSession, transition: BoundaryTransition) -> None:
    value = transition.boundary_sequence
    if value < 0:
        raise ValueError("종료 경계는 음수일 수 없습니다")
    row = await lock_progress(session, transition.note_id)
    if row is None:
        session.add(_progress(transition.note_id, boundary_sequence=value))
        return
    if row.watermark_sequence > value or row.boundary_sequence not in (None, value):
        raise ValueError("종료 경계를 재생할 수 없습니다")
    row.boundary_sequence = value


async def reconcile_lane_block(session: AsyncSession, transition: LaneBlockTransition) -> None:
    if transition.status is LaneStatus.ACTIVE or not transition.failure:
        raise ValueError("차단 상태와 실패 원인이 필요합니다")
    row = await lock_progress(session, transition.note_id)
    if row is None:
        session.add(
            _progress(
                transition.note_id,
                lane_status=transition.status,
                lane_failure=transition.failure,
            )
        )
        return
    current = LaneStatus(row.lane_status)
    if current is LaneStatus.ACTIVE:
        row.lane_status = transition.status.value
        row.lane_failure = transition.failure
        return
    if current is not transition.status or row.lane_failure != transition.failure:
        raise ValueError("이미 차단된 lane의 결과는 바꿀 수 없습니다")


async def lock_progress(session: AsyncSession, note_id: Tsid) -> LiveContextProgressRecord | None:
    return cast(
        LiveContextProgressRecord | None,
        await session.scalar(
            select(LiveContextProgressRecord)
            .where(LiveContextProgressRecord.note_id == str(note_id))
            .with_for_update()
        ),
    )


def _progress(
    note_id: Tsid,
    *,
    boundary_sequence: int | None = None,
    lane_status: LaneStatus = LaneStatus.ACTIVE,
    lane_failure: str | None = None,
) -> LiveContextProgressRecord:
    return LiveContextProgressRecord(
        note_id=str(note_id),
        watermark_sequence=0,
        boundary_sequence=boundary_sequence,
        lane_status=lane_status.value,
        lane_failure=lane_failure,
    )
