from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.live.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)
from heymoa.infrastructure.persistence.live.statements import to_progress

__all__ = ["PgMeetingAnalysisProgress"]


class PgMeetingAnalysisProgress:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        # 한 SELECT의 읽기 시점으로 진행과 전체 이력을 묶고, 모델 입력·payload는 조회하지 않습니다.
        attempt = LiveContextAttemptRecord
        progress = LiveContextProgressRecord
        statement = (
            select(
                progress,
                attempt.run_key,
                attempt.from_sequence,
                attempt.to_sequence,
                attempt.status,
                attempt.next_attempt_at,
            )
            .outerjoin(attempt, attempt.note_id == progress.note_id)
            .where(progress.note_id == str(note_id))
        )
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        if not rows:
            return AnalysisProgress(None, ())
        return AnalysisProgress(
            to_progress(rows[0][0]),
            tuple(
                AnalysisAttempt(
                    parse_tsid(key), note_id, start, end, AttemptStatus(status), next_attempt_at
                )
                for _, key, start, end, status, next_attempt_at in rows
                if key is not None
            ),
        )
