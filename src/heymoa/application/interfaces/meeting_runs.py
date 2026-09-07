from typing import Protocol

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingRuns", "MeetingRunConflictError"]


class MeetingRunConflictError(ValueError):
    """같은 요청의 입력이나 실행 소유권이 충돌합니다."""


class MeetingRuns(Protocol):
    async def accept(self, job: MeetingAnalysisJob) -> MeetingRun: ...

    async def load(self, run_id: Tsid) -> MeetingRun | None: ...

    async def start(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        """외부 실행 lock 소유자만 호출합니다. 접수 실행을 한 번 시작합니다."""
        ...

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RelationResult | EvaluationResult] | RegionFailure,
    ) -> MeetingRun: ...

    async def interrupt(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        """실행 lock을 새로 획득한 호출자가 이전 owner의 미완료 영역을 종결합니다."""
        ...
