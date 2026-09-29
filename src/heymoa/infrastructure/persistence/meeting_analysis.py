from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Boolean, DateTime, LargeBinary, Select, String, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import (
    MeetingNoteDeletedError,
    MeetingRun,
    MeetingRunConflictError,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.meeting_runs import MeetingRuns
from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
    snapshot_job,
    snapshot_references,
)

__all__ = ["MeetingRunRecord", "PgMeetingRuns"]


_DELETED = text("SELECT true FROM deleted_notes WHERE note_id = :note_id")


class MeetingRunRecord(Base):
    __tablename__ = "meeting_analysis_runs"

    request_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(13), unique=True)
    input_version: Mapped[str] = mapped_column(String)
    requested: Mapped[list[str]] = mapped_column(JSONB)
    callback_url: Mapped[str] = mapped_column(String)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String)
    owner: Mapped[str | None] = mapped_column(String(13))
    results: Mapped[dict[str, Any]] = mapped_column(JSONB)
    restarted: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PgMeetingRuns(MeetingRuns):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def accept(self, job: MeetingAnalysisJob) -> MeetingRun:
        snapshot = snapshot_job(job)
        statement = (
            insert(MeetingRunRecord)
            .values(
                request_id=str(job.request_id),
                run_id=str(job.run_id),
                input_version=job.input_version,
                requested=sorted(job.requested),
                callback_url=job.callback.url,
                snapshot=snapshot,
                status=MeetingRunStatus.ACCEPTED.value,
                owner=None,
                results={},
            )
            .on_conflict_do_nothing(index_elements=[MeetingRunRecord.request_id])
        )
        async with self._sessions() as session, session.begin():
            # 삭제 전에 보낸 요청이 NOTE_DELETED 뒤에 오면 행이 영구히 남습니다 (APP-711).
            if await session.scalar(_DELETED, {"note_id": str(job.inputs.note_id)}):
                raise MeetingNoteDeletedError("지운 노트의 분석 요청입니다")
            await session.execute(statement)
            row = await session.scalar(
                select(MeetingRunRecord).where(MeetingRunRecord.request_id == str(job.request_id))
            )
            if row is None:
                raise MeetingRunConflictError("보관된 실행이 없습니다")
            run = _decode(row)
            run.require_snapshot(snapshot)
            return run

    async def load(self, run_id: Tsid) -> MeetingRun | None:
        async with self._sessions() as session:
            row = await session.scalar(_by_run(run_id))
            return _decode(row) if row is not None else None

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            expires_at = await _now(session) + timedelta(seconds=lease_seconds)
            run = _decode(row).start(owner, expires_at)
            _store(row, run)
            return run

    async def restart_stale(self, run_id: Tsid) -> MeetingRun | None:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            return _store_taken(row, _decode(row).restart_stale(await _now(session)))

    async def interrupt_stale(self, run_id: Tsid) -> MeetingRun | None:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            return _store_taken(row, _decode(row).interrupt_stale(await _now(session)))

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).drop_lease(owner, await _now(session))
            _store(row, run)
            return run

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingRun:
        archived = archive_region(region, result)
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).record_region(owner, archived)
            _store(row, run)
            return run

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).interrupt(expected_owner)
            _store(row, run)
            return run

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            run = _decode(row).release(expected_owner)
            _store(row, run)
            return run


def _by_run(run_id: Tsid) -> Select[tuple[MeetingRunRecord]]:
    return select(MeetingRunRecord).where(MeetingRunRecord.run_id == str(run_id))


async def _locked(session: AsyncSession, run_id: Tsid) -> MeetingRunRecord:
    row = await session.scalar(_by_run(run_id).with_for_update())
    if row is None:
        raise MeetingRunConflictError("보관된 실행이 없습니다")
    return row


async def _now(session: AsyncSession) -> datetime:
    """임대는 태스크마다 다른 앱 시계가 아니라 DB 시계로 적고 판정합니다."""
    return cast(datetime, await session.scalar(select(func.now())))


def _store_taken(row: MeetingRunRecord, run: MeetingRun | None) -> MeetingRun | None:
    """행을 잠근 채 판정한 넘겨받기를 적습니다. 임대가 남았으면(None) 쓰지 않습니다."""
    if run is not None:
        _store(row, run)
    return run


def _store(row: MeetingRunRecord, run: MeetingRun) -> None:
    row.status = run.status.value
    row.owner = str(run.owner) if run.owner is not None else None
    row.results = {item.region.value: encode_region(item) for item in run.results}
    row.restarted = run.restarted
    row.lease_expires_at = run.lease_expires_at


def _decode(row: MeetingRunRecord) -> MeetingRun:
    results = tuple(
        decode_region(row.results[region.value])
        for region in AnalysisRegion
        if region.value in row.results
    )
    if set(row.results) != {item.region.value for item in results}:
        raise ValueError("보관 결과의 영역 식별자가 다릅니다")
    return MeetingRun(
        parse_tsid(row.request_id),
        parse_tsid(row.run_id),
        row.input_version,
        frozenset(AnalysisRegion(value) for value in row.requested),
        row.callback_url,
        row.snapshot,
        MeetingRunStatus(row.status),
        parse_tsid(row.owner) if row.owner else None,
        results,
        *snapshot_references(row.snapshot),
        restarted=row.restarted,
        lease_expires_at=row.lease_expires_at,
    )
