from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.feed import FeedPosition, LiveFeedCursors
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.persistence.live_context.rows import LiveContextProgressRow

__all__ = ["PgLiveFeedCursors"]


class PgLiveFeedCursors(LiveFeedCursors):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def active(self) -> tuple[FeedPosition, ...]:
        """`ix_live_context_progress_pending` 를 그대로 탑니다.

        `live_context_progress` 는 영구 보존이라 조건을 느슨하게 잡으면 매 주기가 끝난
        회의 전부를 훑습니다.
        """
        statement = (
            select(LiveContextProgressRow.note_id, LiveContextProgressRow.feed_cursor)
            .where(
                LiveContextProgressRow.lane_status == LaneStatus.ACTIVE.value,
                or_(
                    LiveContextProgressRow.boundary_sequence.is_(None),
                    LiveContextProgressRow.watermark_sequence
                    < LiveContextProgressRow.boundary_sequence,
                ),
            )
            .order_by(LiveContextProgressRow.note_id)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return tuple(FeedPosition(parse_tsid(note_id), cursor) for note_id, cursor in rows)

    async def save(self, note_id: Tsid, cursor: str) -> None:
        statement = (
            update(LiveContextProgressRow)
            .where(LiveContextProgressRow.note_id == str(note_id))
            .values(feed_cursor=cursor)
        )
        async with self._session_factory() as session, session.begin():
            await session.execute(statement)
