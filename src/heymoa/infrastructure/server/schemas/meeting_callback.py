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
    """경로의 requestId 로 server 가 요청 행을 찾으므로 요청이 이미 아는 칸은 되풀이하지 않습니다."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[2] = 2
    """영역 결과를 실제 산출물 모양으로 싣는 콜백 판입니다(APP-922). server 가 이 값으로 본문을 읽습니다."""
    run_id: TsidWire
    input_version: str = Field(min_length=1)
    status: Literal["RUNNING", "TERMINAL"]
    regions: list[_RegionBody] = Field(min_length=1)

    @classmethod
    def as_terminal(cls, run: MeetingAnalysisRunDto) -> "MeetingAnalysisCallback":
        """요청 영역 전부를 싣습니다."""
        if run.status is not MeetingRunStatus.TERMINAL:
            raise ValueError("종결 보관된 실행만 종결로 전달할 수 있습니다")
        return cls._of(run, "TERMINAL")

    @classmethod
    def as_running(cls, run: MeetingAnalysisRunDto) -> "MeetingAnalysisCallback":
        """지금까지 정해진 영역만 싣습니다. 영역 순서는 계약상 뜻이 없습니다."""
        if run.status is not MeetingRunStatus.RUNNING or not run.results:
            raise ValueError("진행 콜백은 실행 중이고 정해진 영역이 있을 때만 보냅니다")
        return cls._of(run, "RUNNING")

    @classmethod
    def _of(
        cls, run: MeetingAnalysisRunDto, status: Literal["RUNNING", "TERMINAL"]
    ) -> "MeetingAnalysisCallback":
        return cls(
            run_id=str(run.run_id),
            input_version=run.input_version,
            status=status,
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
