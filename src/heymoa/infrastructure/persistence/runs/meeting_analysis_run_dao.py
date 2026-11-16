"""회의 분석 실행 보관소입니다. 같은 몸통(`AnalysisRunDao`)에 회의에만 있는 접수 · 영역 보관 · 중단을 더합니다."""

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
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
from heymoa.infrastructure.persistence.database.base_dao import transactional
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteRecord
from heymoa.infrastructure.persistence.runs.analysis_run_dao import AnalysisRunDao
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region, snapshot_job
from heymoa.infrastructure.persistence.runs.records import MeetingRunRecord
from heymoa.infrastructure.persistence.search.note_lock import lock_notes

__all__ = ["MeetingAnalysisRunDao"]


@component
class MeetingAnalysisRunDao(AnalysisRunDao[MeetingAnalysisRunDto], MeetingAnalysisRunRepository):
    record_type = MeetingRunRecord
    missing = MeetingRunConflictError
    running = MeetingRunStatus.RUNNING

    @transactional()
    def get_or_create(self, job: MeetingAnalysisJobDto) -> MeetingAnalysisRunDto:
        session = current_session()
        # 삭제 전에 보낸 요청이 NOTE_DELETED 뒤에 오면 행이 영구히 남습니다 (APP-711).
        note_ids = {job.inputs.note_id, *(note.note_id for note in job.inputs.prior_notes)}
        lock_notes([str(note_id) for note_id in note_ids])
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id.in_(note_ids)))):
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
                claimed_by=None,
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
    def update_region(
        self,
        run_id: Tsid,
        claimed_by: Tsid,
        region: AnalysisRegion,
        result: RegionSuccessDto[RegionResult] | RegionFailureDto,
    ) -> MeetingAnalysisRunDto:
        archived = archive_region(region, result)
        return self._apply(run_id, lambda run: run.record_region(claimed_by, archived))
