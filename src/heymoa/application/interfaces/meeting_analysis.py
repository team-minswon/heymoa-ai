from typing import Protocol

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.progress import AnalysisProgress
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingAnalysisProgress", "MeetingGenerator", "MeetingReadiness"]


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
    ) -> RelationResult | EvaluationResult:
        """지정 영역의 출력을 파싱하고 번호를 복원합니다. 파싱·복원·호출 실패와 취소는 전파하며 결과 수용 판정은 호출자가 합니다."""
        ...
