from typing import Any

from sqlalchemy import LargeBinary, Select, String, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion, MeetingRun, MeetingRunStatus
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.meeting_runs import MeetingRunConflictError, MeetingRuns
from heymoa.infrastructure.persistence.engine import Base
from heymoa.infrastructure.persistence.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
    snapshot_job,
)

__all__ = ["MeetingRunRecord", "PgMeetingRuns"]


class MeetingRunRecord(Base):
    __tablename__ = "meeting_analysis_runs"

    request_id: Mapped[str] = mapped_column(String(13), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(13), unique=True)
    input_version: Mapped[str] = mapped_column(String)
    requested: Mapped[list[str]] = mapped_column(JSONB)
    callback_url: Mapped[str] = mapped_column(String)
    previous_run_id: Mapped[str | None] = mapped_column(String(13))
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String)
    owner: Mapped[str | None] = mapped_column(String(13))
    results: Mapped[dict[str, Any]] = mapped_column(JSONB)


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
                previous_run_id=str(job.previous_run_id) if job.previous_run_id else None,
                snapshot=snapshot,
                status=MeetingRunStatus.ACCEPTED.value,
                owner=None,
                results={},
            )
            .on_conflict_do_nothing(index_elements=[MeetingRunRecord.request_id])
        )
        async with self._sessions() as session, session.begin():
            await session.execute(statement)
            row = await session.scalar(
                select(MeetingRunRecord).where(MeetingRunRecord.request_id == str(job.request_id))
            )
            if row is None or row.snapshot != snapshot:
                raise MeetingRunConflictError("동일 요청 식별자의 입력이 다릅니다")
            return _decode(row)

    async def load(self, run_id: Tsid) -> MeetingRun | None:
        async with self._sessions() as session:
            row = await session.scalar(_by_run(run_id))
            return _decode(row) if row is not None else None

    async def start(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            if row.status != MeetingRunStatus.ACCEPTED:
                raise MeetingRunConflictError("접수 상태의 실행만 시작할 수 있습니다")
            row.status, row.owner = MeetingRunStatus.RUNNING.value, str(owner)
            return _decode(row)

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RelationResult | EvaluationResult] | RegionFailure,
    ) -> MeetingRun:
        archived = archive_region(region, result)
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            _require_owner(row, owner)
            if region not in row.requested:
                raise MeetingRunConflictError("요청하지 않은 영역을 저장할 수 없습니다")
            if region in row.results:
                if decode_region(row.results[region]) != archived:
                    raise MeetingRunConflictError("이미 보관한 영역은 변경할 수 없습니다")
                return _decode(row)
            if row.status != MeetingRunStatus.RUNNING:
                raise MeetingRunConflictError("실행 중 상태에서만 결과를 보관할 수 있습니다")
            row.results = {**row.results, region.value: encode_region(archived)}
            if set(row.results) == set(row.requested):
                row.status = MeetingRunStatus.TERMINAL.value
            return _decode(row)

    async def interrupt(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        async with self._sessions() as session, session.begin():
            row = await _locked(session, run_id)
            _require_owner(row, owner)
            if row.status == MeetingRunStatus.TERMINAL:
                return _decode(row)
            if row.status != MeetingRunStatus.RUNNING:
                raise MeetingRunConflictError("실행 중 기록만 중단으로 종결할 수 있습니다")
            missing = {
                region: encode_region(
                    ArchivedRegion(
                        AnalysisRegion(region),
                        None,
                        None,
                        RegionFailure(
                            "EXECUTION_INTERRUPTED", "실행이 중단되어 새 생성 요청이 필요합니다."
                        ),
                    )
                )
                for region in row.requested
                if region not in row.results
            }
            row.results = {**row.results, **missing}
            row.status = MeetingRunStatus.TERMINAL.value
            return _decode(row)


def _by_run(run_id: Tsid) -> Select[tuple[MeetingRunRecord]]:
    return select(MeetingRunRecord).where(MeetingRunRecord.run_id == str(run_id))


async def _locked(session: AsyncSession, run_id: Tsid) -> MeetingRunRecord:
    row = await session.scalar(_by_run(run_id).with_for_update())
    if row is None:
        raise MeetingRunConflictError("보관된 실행이 없습니다")
    _decode(row)
    return row


def _require_owner(row: MeetingRunRecord, owner: Tsid) -> None:
    if row.owner != str(owner):
        raise MeetingRunConflictError("실행 소유권이 다릅니다")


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
        parse_tsid(row.previous_run_id) if row.previous_run_id else None,
        row.snapshot,
        MeetingRunStatus(row.status),
        parse_tsid(row.owner) if row.owner else None,
        results,
    )
