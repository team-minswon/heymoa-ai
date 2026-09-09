from typing import Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, field_validator, model_validator

from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest, ProjectPurpose
from heymoa.application.dto.project_analysis.run import ProjectRun, ProjectRunStatus
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.project_input import ProjectInputBody, ProjectTsid

__all__ = ["CreateProjectAnalysisRequest", "ProjectAnalysisResponse"]


class CreateProjectAnalysisRequest(Wire):
    request_id: ProjectTsid
    previous_run_id: ProjectTsid | None = None
    purpose: ProjectPurpose
    callback_url: AnyHttpUrl
    inputs: ProjectInputBody

    @field_validator("callback_url", mode="before")
    @classmethod
    def _reject_userinfo(cls, value: object) -> object:
        if isinstance(value, str) and urlsplit(value).username is not None:
            raise ValueError("callback URL에 사용자 정보를 넣을 수 없습니다")
        return value

    @model_validator(mode="after")
    def _require_request(self) -> "CreateProjectAnalysisRequest":
        parts = urlsplit(str(self.callback_url))
        if (
            parts.path != f"/internal/v1/callbacks/project-analyses/{self.request_id}"
            or parts.query
            or parts.fragment
        ):
            raise ValueError("callback 경로가 계약과 다릅니다")
        if (self.purpose is ProjectPurpose.COMPARISON) != (self.inputs.meeting is not None):
            raise ValueError("프로젝트 비교에만 회의 검토본 입력이 필요합니다")
        if (self.purpose is ProjectPurpose.CROSS_PROJECT_LINKS) != bool(self.inputs.related):
            raise ValueError("프로젝트 간 연결에만 관련 프로젝트 입력이 필요합니다")
        return self

    def to_request(self, callback: CallbackTarget) -> ProjectAnalysisRequest:
        return ProjectAnalysisRequest(
            parse_tsid(self.request_id),
            self.purpose,
            self.inputs.to_input(),
            callback,
            parse_tsid(self.previous_run_id) if self.previous_run_id is not None else None,
        )


class _ProjectErrorReceipt(Wire):
    code: str
    message: str


class ProjectAnalysisResponse(Wire):
    request_id: ProjectTsid
    run_id: ProjectTsid
    project_id: ProjectTsid
    note_id: ProjectTsid | None
    input_version: str
    previous_run_id: ProjectTsid | None
    purpose: ProjectPurpose
    status: ProjectRunStatus
    outcome: Literal["PENDING", "SUCCEEDED", "FAILED"]
    result_version: ProjectTsid | None
    error: _ProjectErrorReceipt | None

    @classmethod
    def of(cls, run: ProjectRun) -> "ProjectAnalysisResponse":
        result = run.result
        return cls(
            request_id=str(run.request_id),
            run_id=str(run.run_id),
            project_id=str(run.project_id),
            note_id=str(run.note_id) if run.note_id is not None else None,
            input_version=run.input_version,
            previous_run_id=str(run.previous_run_id) if run.previous_run_id is not None else None,
            purpose=run.purpose,
            status=run.status,
            outcome="PENDING"
            if result is None
            else "FAILED"
            if result.failure is not None
            else "SUCCEEDED",
            result_version=str(result.version)
            if result is not None and result.version is not None
            else None,
            error=_ProjectErrorReceipt(code=result.failure.code, message=result.failure.detail)
            if result is not None and result.failure is not None
            else None,
        )
