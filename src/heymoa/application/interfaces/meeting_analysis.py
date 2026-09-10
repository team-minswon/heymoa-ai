from collections.abc import AsyncGenerator
from typing import Protocol

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionResult,
    RegionSuccess,
    RelationDrafts,
)
from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.dto.meeting_analysis.summary import SummaryDrafts, SummaryInput
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "MeetingAnalysisProgress",
    "MeetingGenerator",
    "MeetingReadiness",
    "MeetingRegionGeneration",
    "MeetingResultNotifier",
]


class MeetingAnalysisProgress(Protocol):
    """회의 진행과 전체 시도 이력을 같은 읽기로 제공합니다. 조회 오류는 전파합니다."""

    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        """terminal·실패 이력을 포함하며, 저장된 진행이 없는 경우와 조회 실패를 구분합니다."""
        ...


class MeetingReadiness(Protocol):
    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
        """준비 실패를 반환합니다. None은 준비 완료이며 취소는 전파합니다."""
        ...


class MeetingGenerator(Protocol):
    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        """관계·평가 영역의 출력을 파싱합니다. 관계는 라벨 그대로의 초안이고 해석·선별은 호출자가 합니다.
        파싱·호출 실패와 취소는 전파합니다."""
        ...

    async def generate_summary(self, inputs: SummaryInput, run_id: Tsid) -> SummaryDrafts:
        """클러스터 골격 위의 서술을 라벨·번호 그대로의 초안으로 받습니다. 해석·검증은 호출자가 합니다."""
        ...


class MeetingRegionGeneration(Protocol):
    def generate(
        self, job: MeetingAnalysisJob
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
        """요청 영역을 한 번씩 반환합니다. 다음 생성 전 호출자가 보관하며 취소는 전파합니다."""
        ...


class MeetingResultNotifier(Protocol):
    async def notify(self, run: MeetingRun, target: CallbackTarget) -> None:
        """보관된 종결 결과만 전달합니다. 전달 실패는 전파하며 결과를 다시 생성하지 않습니다."""
        ...
