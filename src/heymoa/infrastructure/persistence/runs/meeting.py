"""회의 분석 실행 보관소입니다. 같은 몸통(`AnalysisRunDao`)에 회의에만 있는 접수 · 영역 보관 · 중단을 더합니다."""

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import (
    MeetingAnalysisRunDto,
    MeetingNoteDeletedError,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_runs import MeetingAnalysisRunRepository
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.repository import transactional
from heymoa.infrastructure.persistence.database.transaction import current_session, database_now
from heymoa.infrastructure.persistence.deleted_notes import DeletedNoteRecord
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region, snapshot_job
from heymoa.infrastructure.persistence.runs.repository import AnalysisRunDao
from heymoa.infrastructure.persistence.runs.rows import MeetingRunRecord

__all__ = ["MeetingAnalysisRunDao"]


@component
class MeetingAnalysisRunDao(AnalysisRunDao[MeetingAnalysisRunDto], MeetingAnalysisRunRepository):
    record_type = MeetingRunRecord
    missing = MeetingRunConflictError

    @transactional()
    def get_or_create(self, job: MeetingAnalysisJob) -> MeetingAnalysisRunDto:
        session = current_session()
        # 삭제 전에 보낸 요청이 NOTE_DELETED 뒤에 오면 행이 영구히 남습니다 (APP-711).
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id == job.inputs.note_id))):
            raise MeetingNoteDeletedError("지운 노트의 분석 요청입니다")
        snapshot = snapshot_job(job)
        session.execute(
            insert(MeetingRunRecord)
            .values(
                request_id=job.request_id,
                run_id=job.run_id,
                input_version=job.input_version,
                requested=sorted(job.requested),
                callback_url=job.callback.url,
                snapshot=snapshot,
                status=MeetingRunStatus.ACCEPTED,
                owner=None,
                results={},
            )
            .on_conflict_do_nothing(index_elements=[MeetingRunRecord.request_id])
        )
        record = session.get(MeetingRunRecord, job.request_id)
        if record is None:
            raise MeetingRunConflictError("보관된 실행이 없습니다")
        run = record.to_run()
        run.require_snapshot(snapshot)
        return run

    @transactional()
    def interrupt_stale(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        now = database_now()
        return self._take(run_id, lambda run: run.interrupt_stale(now))

    @transactional()
    def update_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingAnalysisRunDto:
        archived = archive_region(region, result)
        return self._change(run_id, lambda run: run.record_region(owner, archived))

    @transactional()
    def update_interrupted(self, run_id: Tsid, expected_owner: Tsid) -> MeetingAnalysisRunDto:
        return self._change(run_id, lambda run: run.interrupt(expected_owner))
