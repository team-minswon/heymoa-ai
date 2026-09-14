from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import MeetingRun, MeetingRunStatus
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.presentation.schemas.base import Wire
from heymoa.presentation.schemas.meeting_input import MeetingInputBody, MeetingTsid

__all__ = ["CreateMeetingAnalysisRequest", "MeetingAnalysisResponse"]


class CreateMeetingAnalysisRequest(Wire):
    request_id: MeetingTsid
    previous_run_id: MeetingTsid | None = None
    requested_regions: Annotated[list[AnalysisRegion], Field(min_length=1, max_length=3)]
    callback_url: AnyHttpUrl
    workspace_id: MeetingTsid
    requested_by: MeetingTsid
    inputs: MeetingInputBody

    @field_validator("callback_url", mode="before")
    @classmethod
    def _reject_userinfo(cls, value: object) -> object:
        if isinstance(value, str) and urlsplit(value).username is not None:
            raise ValueError("callback URL에 사용자 정보를 넣을 수 없습니다")
        return value

    @model_validator(mode="after")
    def _require_request(self) -> "CreateMeetingAnalysisRequest":
        if len(set(self.requested_regions)) != len(self.requested_regions):
            raise ValueError("요청 영역이 중복되었습니다")
        if (
            AnalysisRegion.SUMMARY in self.requested_regions
            and AnalysisRegion.RELATIONS not in self.requested_regions
        ):
            # 요약은 같은 실행의 관계 결과 위에 섭니다. 보존 참조로 대신할 수 없습니다.
            raise ValueError("요약 영역은 같은 요청에 관계 영역이 있어야 합니다")
        parts = urlsplit(str(self.callback_url))
        if (
            parts.path != f"/internal/v1/callbacks/meeting-analyses/{self.request_id}"
            or parts.query
            or parts.fragment
        ):
            raise ValueError("callback 경로가 계약과 다릅니다")
        return self

    def to_request(self, callback: CallbackTarget) -> MeetingAnalysisRequest:
        """접수 전에 원본 참조를 검사합니다. 준비 판단은 실행 서비스가 수행합니다."""
        return MeetingAnalysisRequest(
            parse_tsid(self.request_id),
            self.inputs.to_input(),
            frozenset(self.requested_regions),
            callback,
            KnowledgeReader(parse_tsid(self.workspace_id), parse_tsid(self.requested_by)),
            parse_tsid(self.previous_run_id) if self.previous_run_id is not None else None,
        )


class _RegionErrorReceipt(Wire):
    code: str
    message: str


class _MeetingRegionReceipt(Wire):
    region: AnalysisRegion
    status: Literal["PENDING", "SUCCEEDED", "FAILED"]
    result_version: MeetingTsid | None = None
    error: _RegionErrorReceipt | None = None


class _RetainedResultReceipt(Wire):
    region: AnalysisRegion
    run_id: MeetingTsid
    result_version: MeetingTsid


class MeetingAnalysisResponse(Wire):
    request_id: MeetingTsid
    run_id: MeetingTsid
    note_id: MeetingTsid
    project_id: MeetingTsid
    input_version: str
    previous_run_id: MeetingTsid | None
    status: MeetingRunStatus
    requested_regions: list[AnalysisRegion]
    regions: list[_MeetingRegionReceipt]
    retained_results: list[_RetainedResultReceipt]

    @classmethod
    def of(cls, run: MeetingRun) -> "MeetingAnalysisResponse":
        return cls(
            request_id=str(run.request_id),
            run_id=str(run.run_id),
            note_id=str(run.note_id),
            project_id=str(run.project_id),
            input_version=run.input_version,
            previous_run_id=str(run.previous_run_id) if run.previous_run_id is not None else None,
            status=run.status,
            requested_regions=[region for region in AnalysisRegion if region in run.requested],
            regions=_regions(run),
            retained_results=[
                _RetainedResultReceipt(
                    region=item.region, run_id=str(item.run_id), result_version=str(item.version)
                )
                for item in run.retained
            ],
        )


def _regions(run: MeetingRun) -> list[_MeetingRegionReceipt]:
    results = {item.region: item for item in run.results}
    receipts = []
    for region in AnalysisRegion:
        if region not in run.requested:
            continue
        item = results.get(region)
        receipts.append(
            _MeetingRegionReceipt(
                region=region,
                status="PENDING"
                if item is None
                else "FAILED"
                if item.failure is not None
                else "SUCCEEDED",
                result_version=str(item.version)
                if item is not None and item.version is not None
                else None,
                error=_RegionErrorReceipt(code=item.failure.code, message=item.failure.detail)
                if item is not None and item.failure is not None
                else None,
            )
        )
    return receipts
