from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.feed import FeedPosition, LiveFeedProgress
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.live.rows import LiveContextProgressRecord
from heymoa.infrastructure.persistence.live.statements import lane_upsert_statement

__all__ = ["PgLiveFeedProgress"]


class PgLiveFeedProgress(LiveFeedProgress):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        """`ix_live_context_progress_feed` 를 그대로 탑니다.

        **dispatch 의 `watermark < boundary` 를 안 씁니다.** 마지막 apply 로 watermark 가
        boundary 에 닿는 순간 회의가 목록에서 빠져서, 그 apply 가 만든 operation 을 영영
        못 받습니다. 대신 다 받아낸 뒤 `stop` 이 남긴 상태로 거릅니다 —
        `live_context_progress` 는 영구 보존이라 거를 것이 없으면 매 주기가 끝난 회의
        전부를 훑습니다.
        """
        statement = (
            select(
                LiveContextProgressRecord.note_id,
                LiveContextProgressRecord.feed_cursor,
                LiveContextProgressRecord.boundary_sequence,
                LiveContextProgressRecord.watermark_sequence,
            )
            .where(
                LiveContextProgressRecord.lane_status == LaneStatus.ACTIVE.value,
                LiveContextProgressRecord.feed_stopped.is_(False),
            )
            .order_by(LiveContextProgressRecord.note_id)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return tuple(
            FeedPosition(
                parse_tsid(note_id),
                cursor,
                processed_to_end=boundary is not None and watermark >= boundary,
                watermark=watermark,
            )
            for note_id, cursor, boundary, watermark in rows
        )

    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        statement = (
            update(LiveContextProgressRecord)
            .where(
                LiveContextProgressRecord.note_id == str(note_id),
                LiveContextProgressRecord.feed_cursor.is_not_distinct_from(previous),
            )
            .values(feed_cursor=cursor)
            .returning(LiveContextProgressRecord.note_id)
        )
        async with self._session_factory() as session, session.begin():
            moved = (await session.execute(statement)).scalar_one_or_none()
        return moved is not None

    async def stop_feed(self, note_id: Tsid) -> None:
        await self._update_position(note_id, feed_stopped=True)

    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        async with self._session_factory() as session, session.begin():
            await session.execute(lane_upsert_statement(note_id, status, failure))

    async def _update_position(self, note_id: Tsid, **values: object) -> None:
        statement = (
            update(LiveContextProgressRecord)
            .where(LiveContextProgressRecord.note_id == str(note_id))
            .values(**values)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
