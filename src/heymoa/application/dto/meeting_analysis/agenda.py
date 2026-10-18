"""안건 해석의 입력과 요약 실행의 결과·단위 실패입니다. 함께 관측하는 값이라 한 파일에 둡니다."""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto

__all__ = [
    "AgendaReadingInputDto",
    "AgendaSummaryDto",
    "UnitFailure",
]


@dataclass(frozen=True, slots=True)
class AgendaReadingInputDto:
    """안건 전체의 해석 입력입니다. 근거 발화는 `meeting` 에서 찾습니다."""

    meeting: MeetingInputDto
    proposals: tuple[MeetingProposalDto, ...]
    """발화 순입니다. 모델이 보는 번호가 이 순서입니다."""


class UnitFailure(StrEnum):
    """호출 단위가 대체 결과로 채워진 사유입니다. 회의 영역 실패에 있는 어휘는 그대로 씁니다."""

    TIMEOUT = "GENERATION_TIMEOUT"
    INPUT_TOO_LARGE = "INPUT_TOO_LARGE"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    """구조화 출력이 스키마를 어겼거나 읽히지 않았습니다."""
    REFERENCE_OUT_OF_RANGE = "REFERENCE_OUT_OF_RANGE"
    FAILED = "GENERATION_FAILED"


@dataclass(frozen=True, slots=True)
class AgendaSummaryDto:
    """안건 요약 한 번의 결과와 단계별 대체 사유입니다. 대체 결과도 영역으로는 성공입니다."""

    result: SummaryResultDto
    segmentation: UnitFailure | None
    """회의 뒤 안건 확정이 실패한 사유입니다. 성공했거나 명제가 없어 부르지 않았으면 None 입니다."""
    readings: tuple[UnitFailure | None, ...]
    """처리 단위마다 해석이 대체 결과로 채워진 사유입니다."""
    overview: UnitFailure | None
    """회의 정리가 제목·null 정리로 대신된 사유입니다."""
    dropped_readings: int = 0
    """성공한 안건 해석에서 범위 밖 근거 등으로 버린 항목 수입니다. 대체한 단위는 사유로 셉니다."""
