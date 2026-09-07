from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = ["MeetingAnalysisJob"]


@dataclass(frozen=True, slots=True)
class MeetingAnalysisJob:
    request_id: Tsid
    run_id: Tsid
    inputs: MeetingInput
    input_version: str
    requested: frozenset[AnalysisRegion]
    callback: CallbackTarget
    previous_run_id: Tsid | None = None

    def __post_init__(self) -> None:
        if not self.input_version.strip() or not self.requested:
            raise ValueError("AI 입력 버전과 요청 영역이 필요합니다")
        if self.previous_run_id == self.run_id:
            raise ValueError("재생성은 이전 실행과 다른 식별자를 사용해야 합니다")
