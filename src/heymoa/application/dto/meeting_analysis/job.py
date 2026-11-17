from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.value_objects.language import Language

__all__ = ["MeetingAnalysisJobDto", "MeetingAnalysisRequestDto"]


@dataclass(frozen=True, slots=True)
class MeetingAnalysisRequestDto:
    request_id: Tsid
    inputs: MeetingInputDto
    requested: frozenset[AnalysisRegion]
    callback: CallbackTarget
    reader: KnowledgeReaderDto
    """서버 지식을 조회하는 주체입니다. 결과를 바꾸지 않으므로 입력 버전에 넣지 않습니다."""
    language: Language = Language.KO


@dataclass(frozen=True, slots=True)
class MeetingAnalysisJobDto:
    request_id: Tsid
    run_id: Tsid
    inputs: MeetingInputDto
    input_version: str
    requested: frozenset[AnalysisRegion]
    callback: CallbackTarget
    reader: KnowledgeReaderDto
    """프로젝트 대비에서 서버 지식을 읽는 주체입니다. 보관하지 않고 입력 버전에도 넣지 않습니다."""
    language: Language = Language.KO

    def __post_init__(self) -> None:
        if not self.input_version.strip() or not self.requested:
            raise ValueError("AI 입력 버전과 요청 영역이 필요합니다")
