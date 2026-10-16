"""안건 해석의 입력과 요약 실행의 결과·단위 실패입니다. 함께 관측하는 값이라 한 파일에 둡니다."""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto

__all__ = [
    "AgendaReadingInputDto",
    "AgendaSummaryDto",
    "DroppedItemsDto",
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
class DroppedItemsDto:
    """모델 출력에서 틀려서 버린 항목 수입니다. 단위는 버린 것이 있어도 남은 항목으로 성공합니다.

    해석·종합은 범위 밖 근거 번호와 글이나 근거가 남지 않은 문장을 셉니다.
    """

    reading: int = 0
    """처리 단위 전부를 합친 수입니다."""
    synthesis: int = 0
    reconciliation: int = 0
    """대조 전부를 합친 수입니다. 범위 밖 번호, 앞뒤가 뒤집힌 짝, 같은 앞 결론의 더 앞선 뒤 결론과의 짝을 셉니다."""


@dataclass(frozen=True, slots=True)
class AgendaSummaryDto:
    """안건 요약 한 번의 결과와 단계별 대체 사유입니다. 대체 결과도 영역으로는 성공입니다."""

    result: SummaryResultDto
    segmentation: UnitFailure | None
    """회의 뒤 안건 확정이 실패한 사유입니다. 성공했거나 명제가 없어 부르지 않았으면 None 입니다."""
    readings: tuple[UnitFailure | None, ...]
    """처리 단위마다 해석이 대체 결과로 채워진 사유입니다."""
    synthesis: UnitFailure | None
    """결정 종합이 안건 제목과 결론으로 대신된 사유입니다. 회의 결정 후보가 없어 부르지 않았으면 None 입니다."""
    split_conclusions: int
    """결론이 둘 이상의 처리 단위에서 나온 안건 수입니다. 대조 전 해석으로 셉니다. 단위끼리 서로를 못 보고
    썼으므로 같은 대상에 결론이 둘 나왔을 수 있는 자리이고, 대조를 켜면 이 안건들을 대조합니다."""
    dropped: DroppedItemsDto = DroppedItemsDto()
    """대체되지 않은 단위에서 버린 항목 수입니다. 대체된 단위는 사유로만 셉니다."""
    reconciliations: tuple[UnitFailure | None, ...] = ()
    """조각 결론을 대조한 안건마다 대조가 실패해 조각 결론을 그대로 합친 사유입니다. 길이가 대조한 안건 수입니다."""
    changed_conclusions: int = 0
    """대조가 뒤 결론으로 바뀌었다고 판정해 결론에서 뺀 앞 결론 수입니다."""
