from typing import Literal

from pydantic import ConfigDict, Field

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import ArchivedRegion, MeetingRun, MeetingRunStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingEvaluationBody,
    MeetingRelationsBody,
    MeetingSummaryBody,
)
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["MeetingAnalysisCallback"]


class _MeetingRegionErrorBody(ServerBody):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class _RelationsSucceededBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: Literal[AnalysisRegion.RELATIONS] = AnalysisRegion.RELATIONS
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_version: TsidWire
    result: MeetingRelationsBody


class _EvaluationSucceededBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: Literal[AnalysisRegion.EVALUATION] = AnalysisRegion.EVALUATION
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_version: TsidWire
    result: MeetingEvaluationBody


class _SummarySucceededBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: Literal[AnalysisRegion.SUMMARY] = AnalysisRegion.SUMMARY
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_version: TsidWire
    result: MeetingSummaryBody


class _RegionFailedBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: AnalysisRegion
    status: Literal["FAILED"] = "FAILED"
    error: _MeetingRegionErrorBody


class _RetainedResultBody(ServerBody):
    region: AnalysisRegion
    run_id: TsidWire
    result_version: TsidWire


type _RegionBody = (
    _RelationsSucceededBody | _EvaluationSucceededBody | _SummarySucceededBody | _RegionFailedBody
)


class MeetingAnalysisCallback(ServerBody):
    model_config = ConfigDict(extra="forbid")
    request_id: TsidWire
    run_id: TsidWire
    note_id: TsidWire
    project_id: TsidWire
    input_version: str = Field(min_length=1)
    previous_run_id: TsidWire | None
    status: Literal["TERMINAL"] = "TERMINAL"
    requested_regions: list[AnalysisRegion] = Field(min_length=1, max_length=3)
    regions: list[_RegionBody]
    retained_results: list[_RetainedResultBody]

    @classmethod
    def of(cls, run: MeetingRun) -> "MeetingAnalysisCallback":
        if run.status is not MeetingRunStatus.TERMINAL:
            raise ValueError("종결 보관된 실행만 전달할 수 있습니다")
        return cls(
            request_id=str(run.request_id),
            run_id=str(run.run_id),
            note_id=str(run.note_id),
            project_id=str(run.project_id),
            input_version=run.input_version,
            previous_run_id=str(run.previous_run_id) if run.previous_run_id is not None else None,
            requested_regions=[region for region in AnalysisRegion if region in run.requested],
            regions=[_region(item) for item in run.results],
            retained_results=[
                _RetainedResultBody(
                    region=item.region, run_id=str(item.run_id), result_version=str(item.version)
                )
                for item in run.retained
            ],
        )


def _region(item: ArchivedRegion) -> _RegionBody:
    if item.failure is not None:
        return _RegionFailedBody(
            region=item.region,
            error=_MeetingRegionErrorBody(code=item.failure.code, message=item.failure.detail),
        )
    result = parse_archived_result(item)
    if isinstance(result, MeetingRelationsBody):
        return _RelationsSucceededBody(result_version=str(item.version), result=result)
    if isinstance(result, MeetingSummaryBody):
        return _SummarySucceededBody(result_version=str(item.version), result=result)
    return _EvaluationSucceededBody(result_version=str(item.version), result=result)
