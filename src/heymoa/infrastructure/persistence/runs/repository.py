"""회의 · 프로젝트 실행 보관소가 같이 쓰는 몸통입니다. 행을 잠그고 → 도메인 규칙을 적용하고 → 레코드에 반영합니다.

임대 판정(누가 쥐었나 · 지났나)은 도메인 `MeetingRun` · `ProjectRun` 이 하고, 시각은 DB 시계로 넘깁니다
(ADR 2026-09-29-analysis-run-lease). 커밋은 트랜잭션 경계가 합니다.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, ClassVar, Protocol, Self

from sqlalchemy import select

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.repository import PgRepository, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    Purpose,
    current_session,
    database_now,
)
from heymoa.infrastructure.persistence.runs.rows import RunRecord

__all__ = ["PgRuns"]


class _LeasedRun(Protocol):
    def start(self, owner: Tsid, lease_expires_at: datetime) -> Self: ...

    def restart_stale(self, now: datetime) -> Self | None: ...

    def release(self, expected_owner: Tsid) -> Self: ...

    def drop_lease(self, owner: Tsid, now: datetime) -> Self: ...


class PgRuns[RunT: _LeasedRun](PgRepository, purpose=Purpose.ANALYSIS):
    record_type: ClassVar[type[RunRecord]]
    missing: ClassVar[type[Exception]]

    @transactional(READ_ONLY)
    def load(self, run_id: Tsid) -> RunT | None:
        record: Any = current_session().scalar(
            select(self.record_type).where(self.record_type.run_id == run_id)
        )
        return record.to_run() if record is not None else None

    @transactional()
    def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> RunT:
        expires_at = database_now() + timedelta(seconds=lease_seconds)
        return self._change(run_id, lambda run: run.start(owner, expires_at))

    @transactional()
    def restart_stale(self, run_id: Tsid) -> RunT | None:
        now = database_now()
        return self._take(run_id, lambda run: run.restart_stale(now))

    @transactional()
    def release(self, run_id: Tsid, expected_owner: Tsid) -> RunT:
        return self._change(run_id, lambda run: run.release(expected_owner))

    @transactional()
    def drop_lease(self, run_id: Tsid, owner: Tsid) -> RunT:
        now = database_now()
        return self._change(run_id, lambda run: run.drop_lease(owner, now))

    def _change(self, run_id: Tsid, rule: Callable[[RunT], RunT]) -> RunT:
        """행을 잠그고 규칙을 적용합니다. 바뀐 칸은 커밋 때 UPDATE 로 나갑니다."""
        record = self._locked(run_id)
        run = rule(record.to_run())
        record.apply(run)
        return run

    def _take(self, run_id: Tsid, rule: Callable[[RunT], RunT | None]) -> RunT | None:
        """규칙이 넘겨받기를 거절하면(None) 아무것도 쓰지 않습니다."""
        record = self._locked(run_id)
        run = rule(record.to_run())
        if run is not None:
            record.apply(run)
        return run

    def _locked(self, run_id: Tsid) -> Any:
        record = current_session().scalar(
            select(self.record_type).where(self.record_type.run_id == run_id).with_for_update()
        )
        if record is None:
            raise self.missing("보관된 실행이 없습니다")
        return record
