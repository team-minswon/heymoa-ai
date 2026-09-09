from typing import Any

from sqlalchemy import LargeBinary, Select, String, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectPurpose,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.run import (
    ProjectRun,
    ProjectRunConflictError,
    ProjectRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_analysis import ProjectRuns
from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.project_archive import (
    archive_result,
    decode_result,
    encode_result,
    snapshot_job,
    snapshot_references,
)

__all__ = ["ProjectRunRecord", "PgProjectRuns"]


class ProjectRunRecord(Base):
    __tablename__ = "project_analysis_runs"

    request_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(13), unique=True)
    input_version: Mapped[str] = mapped_column(String)
    purpose: Mapped[str] = mapped_column(String)
    callback_url: Mapped[str] = mapped_column(String)
    previous_run_id: Mapped[str | None] = mapped_column(String(13))
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String)
    owner: Mapped[str | None] = mapped_column(String(13))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class PgProjectRuns(ProjectRuns):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def accept(self, job: ProjectAnalysisJob) -> ProjectRun:
        snapshot = snapshot_job(job)
        request = job.request
        statement = (
            insert(ProjectRunRecord)
            .values(
                request_id=str(request.request_id),
                run_id=str(job.run_id),
                input_version=job.input_version,
                purpose=request.purpose.value,
                callback_url=request.callback.url,
                previous_run_id=str(request.previous_run_id) if request.previous_run_id else None,
                snapshot=snapshot,
                status=ProjectRunStatus.ACCEPTED.value,
                owner=None,
                result=None,
            )
            .on_conflict_do_nothing(index_elements=[ProjectRunRecord.request_id])
        )
        async with self._sessions() as session, session.begin():
            await session.execute(statement)
            row = await session.scalar(
                select(ProjectRunRecord).where(
                    ProjectRunRecord.request_id == str(request.request_id)
                )
            )
            if row is None:
                raise ProjectRunConflictError("보관된 프로젝트 실행이 없습니다")
            run = _decode(row)
            run.require_snapshot(snapshot)
            if run.previous_run_id is not None:
                previous = await session.scalar(_by_run(run.previous_run_id))
                if previous is None:
                    raise ProjectRunConflictError("이전 프로젝트 실행이 없습니다")
                run.require_previous(_decode(previous))
            return run

    async def load(self, run_id: Tsid) -> ProjectRun | None:
        async with self._sessions() as session:
            row = await session.scalar(_by_run(run_id))
            return _decode(row) if row is not None else None

    async def start(self, run_id: Tsid, owner: Tsid) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).start(owner)
            _store(row, run)
            return run

    async def save_result(
        self,
        run_id: Tsid,
        owner: Tsid,
        result: ProjectSuccess | ProjectFailure,
    ) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row)
            run = run.record_result(owner, archive_result(run.purpose, result))
            _store(row, run)
            return run

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).interrupt(expected_owner)
            _store(row, run)
            return run


def _by_run(run_id: Tsid) -> Select[tuple[ProjectRunRecord]]:
    return select(ProjectRunRecord).where(ProjectRunRecord.run_id == str(run_id))


async def _locked(session: AsyncSession, run_id: Tsid) -> ProjectRunRecord:
    row = await session.scalar(_by_run(run_id).with_for_update())
    if row is None:
        raise ProjectRunConflictError("보관된 프로젝트 실행이 없습니다")
    return row


def _store(row: ProjectRunRecord, run: ProjectRun) -> None:
    row.status = run.status.value
    row.owner = str(run.owner) if run.owner is not None else None
    row.result = encode_result(run.result) if run.result is not None else None


def _decode(row: ProjectRunRecord) -> ProjectRun:
    project_id, note_id = snapshot_references(row.snapshot)
    return ProjectRun(
        parse_tsid(row.request_id),
        parse_tsid(row.run_id),
        row.input_version,
        ProjectPurpose(row.purpose),
        project_id,
        note_id,
        row.callback_url,
        parse_tsid(row.previous_run_id) if row.previous_run_id else None,
        row.snapshot,
        ProjectRunStatus(row.status),
        parse_tsid(row.owner) if row.owner else None,
        decode_result(row.result) if row.result is not None else None,
    )
