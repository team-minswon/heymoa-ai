from typing import Literal

from pydantic import ConfigDict, Field

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingItemEnrichmentBody,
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


class _SummarySucceededBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: Literal[AnalysisRegion.SUMMARY] = AnalysisRegion.SUMMARY
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_version: TsidWire
    result: MeetingSummaryBody


class _ItemEnrichmentSucceededBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: Literal[AnalysisRegion.ITEM_ENRICHMENT] = AnalysisRegion.ITEM_ENRICHMENT
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    result_version: TsidWire
    result: MeetingItemEnrichmentBody


class _RegionFailedBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    region: AnalysisRegion
    status: Literal["FAILED"] = "FAILED"
    error: _MeetingRegionErrorBody


type _RegionBody = (
    _RelationsSucceededBody
    | _SummarySucceededBody
    | _ItemEnrichmentSucceededBody
    | _RegionFailedBody
)


class MeetingAnalysisCallback(ServerBody):
    model_config = ConfigDict(extra="forbid")
    request_id: TsidWire
    run_id: TsidWire
    note_id: TsidWire
    project_id: TsidWire
    input_version: str = Field(min_length=1)
    status: Literal["TERMINAL"] = "TERMINAL"
    requested_regions: list[AnalysisRegion] = Field(min_length=1, max_length=len(AnalysisRegion))
    regions: list[_RegionBody]

    @classmethod
    def of(cls, run: MeetingAnalysisRunDto) -> "MeetingAnalysisCallback":
        if run.status is not MeetingRunStatus.TERMINAL:
            raise ValueError("종결 보관된 실행만 전달할 수 있습니다")
        return cls(
            request_id=str(run.request_id),
            run_id=str(run.run_id),
            note_id=str(run.note_id),
            project_id=str(run.project_id),
            input_version=run.input_version,
            requested_regions=[region for region in AnalysisRegion if region in run.requested],
            regions=[_region(item) for item in run.results],
        )


def _region(item: ArchivedRegionDto) -> _RegionBody:
    if item.failure is not None:
        return _RegionFailedBody(
            region=item.region,
            error=_MeetingRegionErrorBody(code=item.failure.code, message=item.failure.detail),
        )
    result = parse_archived_result(item)
    if isinstance(result, MeetingRelationsBody):
        return _RelationsSucceededBody(result_version=str(item.version), result=result)
    if isinstance(result, MeetingItemEnrichmentBody):
        return _ItemEnrichmentSucceededBody(result_version=str(item.version), result=result)
    return _SummarySucceededBody(result_version=str(item.version), result=result)
