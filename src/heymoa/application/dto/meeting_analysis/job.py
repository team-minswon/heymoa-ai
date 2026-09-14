from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = ["MeetingAnalysisJob", "MeetingAnalysisRequest", "RetainedRegion"]


@dataclass(frozen=True, slots=True)
class RetainedRegion:
    region: AnalysisRegion
    run_id: Tsid
    version: Tsid


@dataclass(frozen=True, slots=True)
class MeetingAnalysisRequest:
    request_id: Tsid
    inputs: MeetingInput
    requested: frozenset[AnalysisRegion]
    callback: CallbackTarget
    reader: KnowledgeReader
    """서버 지식 조회의 주체입니다. 결과를 바꾸지 않아 입력 버전에 넣지 않습니다."""
    previous_run_id: Tsid | None = None


@dataclass(frozen=True, slots=True)
class MeetingAnalysisJob:
    request_id: Tsid
    run_id: Tsid
    inputs: MeetingInput
    input_version: str
    requested: frozenset[AnalysisRegion]
    callback: CallbackTarget
    reader: KnowledgeReader
    """프로젝트 대비가 서버 지식을 읽는 주체입니다. 보관하지 않고 입력 버전에도 넣지 않습니다."""
    previous_run_id: Tsid | None = None

    retained: tuple[RetainedRegion, ...] = ()

    def __post_init__(self) -> None:
        if not self.input_version.strip() or not self.requested:
            raise ValueError("AI 입력 버전과 요청 영역이 필요합니다")
        if self.previous_run_id == self.run_id:
            raise ValueError("재생성은 이전 실행과 다른 식별자를 사용해야 합니다")
