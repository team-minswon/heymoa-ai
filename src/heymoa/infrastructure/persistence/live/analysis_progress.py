from sqlalchemy import select

from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
)
from heymoa.infrastructure.persistence.live.rows import LiveAttemptRecord, LiveProgressRecord

__all__ = ["PgMeetingAnalysisProgress"]


@component
class PgMeetingAnalysisProgress(PgRepository, purpose=Purpose.ANALYSIS):
    @transactional(READ_ONLY)
    def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        # 한 SELECT의 읽기 시점으로 진행과 전체 이력을 묶고, 모델 입력·payload는 조회하지 않습니다.
        attempt = LiveAttemptRecord
        progress = LiveProgressRecord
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
            .where(progress.note_id == note_id)
        )
        rows = current_session().execute(statement).all()
        if not rows:
            return AnalysisProgress(None, ())
        return AnalysisProgress(
            rows[0][0].to_progress(),
            tuple(
                AnalysisAttempt(key, note_id, start, end, status, next_attempt_at)
                for _, key, start, end, status, next_attempt_at in rows
                if key is not None
            ),
        )
