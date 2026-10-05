"""회의 · 프로젝트 실행 보관소가 같이 쓰는 몸통입니다. 행을 잠그고 → 도메인 규칙을 적용하고 → 레코드에 반영합니다.

담당 판정(누가 쥐었나 · 지났나)은 도메인 `MeetingRun` · `ProjectRun` 이 하고, 시각은 DB 시계로 넘깁니다
(ADR 2026-09-29-analysis-run-lease). 커밋은 트랜잭션 경계가 합니다.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import select

from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
    database_now,
)
from heymoa.infrastructure.persistence.runs.records import RunRecord

__all__ = ["AnalysisRunDao"]


class AnalysisRunDao[RunT](BaseDao):
    """회의 · 프로젝트 실행 보관소의 몸통입니다. 담당 잡기 · 놓기 · 이어받기 같은 판정은 도메인 Dto 의 규칙이 하고,
    여기서는 행을 잠그고 그 규칙을 DB 시계의 지금과 함께 적용해 저장합니다(ADR 2026-09-29-analysis-run-lease)."""

    record_type: ClassVar[type[RunRecord]]
    missing: ClassVar[type[Exception]]

    @transactional(READ_ONLY)
    def find_by_id(self, run_id: Tsid) -> RunT | None:
        record: Any = current_session().scalar(
            select(self.record_type).where(self.record_type.run_id == run_id)
        )
        return record.to_run() if record is not None else None

    @transactional(READ_ONLY)
    def find_by_request_id(self, request_id: Tsid) -> RunT | None:
        record: Any = current_session().get(self.record_type, request_id)
        return record.to_run() if record is not None else None

    @transactional()
    def update(self, run_id: Tsid, change: Callable[[RunT, datetime], RunT]) -> RunT:
        """행을 잠그고 `change(실행, DB 시계의 지금)` 을 적용해 저장합니다. 규칙이 올린 충돌은 그대로 올립니다."""
        record = self._locked(run_id)
        run = change(record.to_run(), database_now())
        record.apply(run)
        return run

    @transactional()
    def try_update(
        self, run_id: Tsid, change: Callable[[RunT, datetime], RunT | None]
    ) -> RunT | None:
        """`change` 가 None 이면 아무것도 쓰지 않고 None 입니다. 담당 기한이 남은 실행을 이어받지 않는 자리입니다."""
        record = self._locked(run_id)
        run = change(record.to_run(), database_now())
        if run is not None:
            record.apply(run)
        return run

    def _apply(self, run_id: Tsid, rule: Callable[[RunT], RunT]) -> RunT:
        """경계 안에서 행을 잠그고 규칙을 적용합니다. 보관 직렬화가 필요한 쓰기(영역 · 결과)가 씁니다."""
        record = self._locked(run_id)
        run = rule(record.to_run())
        record.apply(run)
        return run

    def _locked(self, run_id: Tsid) -> Any:
        record = current_session().scalar(
            select(self.record_type).where(self.record_type.run_id == run_id).with_for_update()
        )
        if record is None:
            raise self.missing("보관된 실행이 없습니다")
        return record
