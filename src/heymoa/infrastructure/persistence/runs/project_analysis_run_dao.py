"""프로젝트 분석 실행 보관소입니다. 같은 몸통(`AnalysisRunDao`)에 프로젝트에만 있는 접수 · 결과 보관을 더합니다."""

from sqlalchemy.dialects.postgresql import insert

from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectFailureDto,
    ProjectSuccessDto,
)
from heymoa.application.dto.project_analysis.run import (
    ProjectAnalysisRunDto,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_analysis import ProjectAnalysisRunRepository
from heymoa.infrastructure.injection import component
from heymoa.infrastructure.persistence.database.base_dao import transactional
from heymoa.infrastructure.persistence.database.transaction import current_session
from heymoa.infrastructure.persistence.runs.analysis_run_dao import AnalysisRunDao
from heymoa.infrastructure.persistence.runs.project_archive import archive_result, snapshot_job
from heymoa.infrastructure.persistence.runs.records import ProjectRunRecord

__all__ = ["ProjectAnalysisRunDao"]


@component
class ProjectAnalysisRunDao(AnalysisRunDao[ProjectAnalysisRunDto], ProjectAnalysisRunRepository):
    record_type = ProjectRunRecord
    missing = ProjectRunConflictError
    running = ProjectRunStatus.RUNNING

    @transactional()
    def get_or_create(self, job: ProjectAnalysisJobDto) -> ProjectAnalysisRunDto:
        snapshot = snapshot_job(job)
        request = job.request
        session = current_session()
        session.execute(
            insert(ProjectRunRecord)
            .values(
                request_id=request.request_id,
                run_id=job.run_id,
                input_version=job.input_version,
                purpose=request.purpose,
                callback_url=request.callback.url,
                snapshot=snapshot,
                status=ProjectRunStatus.ACCEPTED,
                claimed_by=None,
                result=None,
            )
            .on_conflict_do_nothing(index_elements=[ProjectRunRecord.request_id])
        )
        record = session.get(ProjectRunRecord, request.request_id)
        if record is None:
            raise ProjectRunConflictError("보관된 프로젝트 실행이 없습니다")
        run = record.to_run()
        run.require_snapshot(snapshot)
        return run

    @transactional()
    def update_result(
        self, run_id: Tsid, claimed_by: Tsid, result: ProjectSuccessDto | ProjectFailureDto
    ) -> ProjectAnalysisRunDto:
        archived = archive_result(result)
        return self._apply(run_id, lambda run: run.record_result(claimed_by, archived))
