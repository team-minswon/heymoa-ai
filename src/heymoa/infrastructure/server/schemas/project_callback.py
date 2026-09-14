from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.project_results import ProjectSummaryBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["ProjectAnalysisCallback"]


class _ProjectErrorBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ProjectAnalysisCallback(ServerBody):
    model_config = ConfigDict(extra="forbid")
    request_id: TsidWire
    run_id: TsidWire
    project_id: TsidWire
    note_id: TsidWire | None
    """계약에 남은 회의 칸입니다. 회의와 견주는 목적이 없어져 늘 비어 있습니다."""
    input_version: str = Field(min_length=1)
    previous_run_id: TsidWire | None
    purpose: ProjectPurpose
    status: Literal["TERMINAL"]
    outcome: Literal["SUCCEEDED", "FAILED"]
    result_version: TsidWire | None
    result: ProjectSummaryBody | None
    error: _ProjectErrorBody | None

    @model_validator(mode="after")
    def _require_result(self) -> "ProjectAnalysisCallback":
        if self.outcome == "FAILED":
            if self.error is None or self.result is not None or self.result_version is not None:
                raise ValueError("실패 callback에는 오류만 필요합니다")
        elif self.error is not None or self.result_version is None or self.result is None:
            raise ValueError("성공 callback에는 결과와 버전이 필요합니다")
        return self

    @classmethod
    def of(cls, run: ProjectRun) -> "ProjectAnalysisCallback":
        if run.status is not ProjectRunStatus.TERMINAL or run.result is None:
            raise ValueError("종결 보관된 프로젝트 실행만 전달할 수 있습니다")
        result = run.result
        return cls(
            request_id=str(run.request_id),
            run_id=str(run.run_id),
            project_id=str(run.project_id),
            note_id=None,
            input_version=run.input_version,
            previous_run_id=str(run.previous_run_id) if run.previous_run_id is not None else None,
            purpose=run.purpose,
            status="TERMINAL",
            outcome="FAILED" if result.failure is not None else "SUCCEEDED",
            result_version=str(result.version) if result.version is not None else None,
            result=parse_archived_result(result) if result.failure is None else None,
            error=_ProjectErrorBody(code=result.failure.code, message=result.failure.detail)
            if result.failure is not None
            else None,
        )
