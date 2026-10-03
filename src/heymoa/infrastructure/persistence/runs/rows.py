"""회의 · 프로젝트 분석 실행 행입니다. 레코드 ↔ 도메인 변환을 레코드가 갖습니다."""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto, MeetingRunStatus
from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.run import ProjectAnalysisRunDto, ProjectRunStatus
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.database.columns import Base, TsidColumn, text_enum
from heymoa.infrastructure.persistence.runs.meeting_archive import (
    decode_region,
    encode_region,
    snapshot_references,
)
from heymoa.infrastructure.persistence.runs.project_archive import (
    decode_result,
    encode_result,
    snapshot_project_id,
)

__all__ = ["MeetingRunRecord", "ProjectRunRecord", "RunRecord"]


class RunRecord(Base):
    """두 실행 표가 같이 갖는 칸입니다. 표는 따로이고 이 클래스는 칸 선언만 나눕니다."""

    __abstract__ = True

    request_id: Mapped[Tsid] = mapped_column(TsidColumn, primary_key=True)
    run_id: Mapped[Tsid] = mapped_column(TsidColumn, unique=True)
    input_version: Mapped[str] = mapped_column(String)
    callback_url: Mapped[str] = mapped_column(String)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    claimed_by: Mapped[Tsid | None] = mapped_column("owner", TsidColumn)
    restarted: Mapped[bool] = mapped_column(Boolean, default=False)
    claimed_until: Mapped[datetime | None] = mapped_column(
        "lease_expires_at", DateTime(timezone=True)
    )


class MeetingRunRecord(RunRecord):
    __tablename__ = "meeting_analysis_runs"

    requested: Mapped[list[str]] = mapped_column(JSONB)
    status: Mapped[MeetingRunStatus] = mapped_column(text_enum(MeetingRunStatus))
    results: Mapped[dict[str, Any]] = mapped_column(JSONB)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    """지운 노트 청소가 최근 접수만 훑는 기준입니다(APP-711)."""

    def to_run(self) -> MeetingAnalysisRunDto:
        results = tuple(
            decode_region(self.results[region.value])
            for region in AnalysisRegion
            if region.value in self.results
        )
        if set(self.results) != {item.region.value for item in results}:
            raise ValueError("보관 결과의 영역 식별자가 다릅니다")
        return MeetingAnalysisRunDto(
            self.request_id,
            self.run_id,
            self.input_version,
            frozenset(AnalysisRegion(value) for value in self.requested),
            self.callback_url,
            self.snapshot,
            self.status,
            self.claimed_by,
            results,
            *snapshot_references(self.snapshot),
            restarted=self.restarted,
            claimed_until=self.claimed_until,
        )

    def apply(self, run: MeetingAnalysisRunDto) -> None:
        self.status = run.status
        self.claimed_by = run.claimed_by
        self.results = {item.region.value: encode_region(item) for item in run.results}
        self.restarted = run.restarted
        self.claimed_until = run.claimed_until


class ProjectRunRecord(RunRecord):
    __tablename__ = "project_analysis_runs"

    purpose: Mapped[ProjectPurpose] = mapped_column(text_enum(ProjectPurpose))
    status: Mapped[ProjectRunStatus] = mapped_column(text_enum(ProjectRunStatus))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    def to_run(self) -> ProjectAnalysisRunDto:
        return ProjectAnalysisRunDto(
            self.request_id,
            self.run_id,
            self.input_version,
            self.purpose,
            snapshot_project_id(self.snapshot),
            self.callback_url,
            self.snapshot,
            self.status,
            self.claimed_by,
            decode_result(self.result) if self.result is not None else None,
            self.restarted,
            self.claimed_until,
        )

    def apply(self, run: ProjectAnalysisRunDto) -> None:
        self.status = run.status
        self.claimed_by = run.claimed_by
        self.result = encode_result(run.result) if run.result is not None else None
        self.restarted = run.restarted
        self.claimed_until = run.claimed_until
