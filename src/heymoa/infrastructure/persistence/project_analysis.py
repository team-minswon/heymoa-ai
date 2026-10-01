from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Boolean, DateTime, LargeBinary, Select, String, select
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
from heymoa.infrastructure.persistence.engine import Base, database_now
from heymoa.infrastructure.persistence.project_archive import (
    archive_result,
    decode_result,
    encode_result,
    snapshot_job,
    snapshot_project_id,
)

__all__ = ["ProjectRunRecord", "PgProjectRuns"]


class ProjectRunRecord(Base):
    __tablename__ = "project_analysis_runs"

    request_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(13), unique=True)
    input_version: Mapped[str] = mapped_column(String)
    purpose: Mapped[str] = mapped_column(String)
    callback_url: Mapped[str] = mapped_column(String)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String)
    owner: Mapped[str | None] = mapped_column(String(13))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    restarted: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
            return run

    async def load(self, run_id: Tsid) -> ProjectRun | None:
        async with self._sessions() as session:
            row = await session.scalar(_by_run(run_id))
            return _decode(row) if row is not None else None

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            expires_at = await database_now(session) + timedelta(seconds=lease_seconds)
            run = _decode(row).start(owner, expires_at)
            _store(row, run)
            return run

    async def restart_stale(self, run_id: Tsid) -> ProjectRun | None:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).restart_stale(await database_now(session))
            if run is not None:
                _store(row, run)
            return run

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).release(expected_owner)
            _store(row, run)
            return run

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> ProjectRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).drop_lease(owner, await database_now(session))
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
            run = run.record_result(owner, archive_result(result))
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
    row.restarted = run.restarted
    row.lease_expires_at = run.lease_expires_at


def _decode(row: ProjectRunRecord) -> ProjectRun:
    return ProjectRun(
        parse_tsid(row.request_id),
        parse_tsid(row.run_id),
        row.input_version,
        ProjectPurpose(row.purpose),
        snapshot_project_id(row.snapshot),
        row.callback_url,
        row.snapshot,
        ProjectRunStatus(row.status),
        parse_tsid(row.owner) if row.owner else None,
        decode_result(row.result) if row.result is not None else None,
        row.restarted,
        row.lease_expires_at,
    )
