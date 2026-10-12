"""안건 해석·결정 종합·조각 결론 대조 호출이 주고받는 값과 안건 요약의 결과입니다.

모델은 명제를 입력에 실린 순서의 1 기반 번호로 가리킵니다. 초안은 번호를 그대로 옮기고, 번호를
명제로 되돌리고 범위를 검사하는 것은 application 의 몫입니다. 대조는 명제 대신 결론 문장을 같은 1 기반
번호로 가리킵니다. 세 호출이 같은 번호 규칙을 나눠 써서
한 파일에 둡니다.
"""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto, SummarySentenceDto

__all__ = [
    "TopicOverviewDto",
    "AgendaReadingDraftDto",
    "AgendaReadingInputDto",
    "AgendaSummaryDto",
    "ConclusionChangeDraftDto",
    "DecisionSynthesisDraftDto",
    "DecisionSynthesisInputDto",
    "DroppedItemsDto",
    "NumberedSentenceDraftDto",
    "TopicLineDraftDto",
    "ReconciliationDraftDto",
    "ReconciliationInputDto",
    "UnitFailure",
]


@dataclass(frozen=True, slots=True)
class NumberedSentenceDraftDto:
    text: str
    proposals: tuple[int, ...]
    """근거 명제의 1 기반 번호입니다. 그 호출 입력의 `proposals` 순서를 가리킵니다."""


@dataclass(frozen=True, slots=True)
class AgendaReadingInputDto:
    """처리 단위 하나의 해석 입력입니다. 근거 발화는 `meeting` 에서 찾습니다."""

    meeting: MeetingInputDto
    proposals: tuple[MeetingProposalDto, ...]
    """발화 순입니다. 모델이 보는 번호가 이 순서입니다."""


@dataclass(frozen=True, slots=True)
class AgendaReadingDraftDto:
    title: str
    description: tuple[NumberedSentenceDraftDto, ...]
    conclusions: tuple[NumberedSentenceDraftDto, ...]
    open_items: tuple[NumberedSentenceDraftDto, ...]


@dataclass(frozen=True, slots=True)
class TopicOverviewDto:
    agenda: int
    """요약 안의 안건 순번(1 기반)입니다. 해석이 없어 빠진 안건이 있어도 한 줄이 제 안건에 붙게 합니다."""
    title: str
    description: tuple[str, ...]
    open_items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DecisionSynthesisInputDto:
    proposals: tuple[MeetingProposalDto, ...]
    """회의 결정 후보인 결정·할 일입니다. 마지막으로 다룬 순서라 번호가 클수록 회의에서 나중까지 다뤘습니다."""
    conclusions: tuple[SummarySentenceDto, ...]
    """안건 해석의 결론입니다. 해석과 동시에 돌면 비어 있습니다."""
    topics: tuple[TopicOverviewDto, ...] = ()
    """회의 한 문장을 쓰는 재료입니다. 안건마다 제목과 해석이 쓴 설명·남은 일을 다룬 순서로 둡니다."""


@dataclass(frozen=True, slots=True)
class TopicLineDraftDto:
    topic: int
    """입력 주제의 1 기반 번호입니다."""
    text: str


@dataclass(frozen=True, slots=True)
class DecisionSynthesisDraftDto:
    headline: str
    decisions: tuple[NumberedSentenceDraftDto, ...]
    topic_lines: tuple[TopicLineDraftDto, ...] = ()


@dataclass(frozen=True, slots=True)
class ReconciliationInputDto:
    """여러 처리 단위로 나뉜 안건 하나의 조각 결론입니다."""

    conclusions: tuple[tuple[int, SummarySentenceDto], ...]
    """(조각 순번, 결론)입니다. 근거 명제를 마지막으로 다룬 순서라 뒤일수록 회의에서 나중까지 다뤘습니다.
    모델이 보는 결론 번호가 이 순서의 1 기반 번호입니다. 조각 순번은 0 기반입니다."""


@dataclass(frozen=True, slots=True)
class ConclusionChangeDraftDto:
    """같은 대상에 대한 앞 결론이 뒤 결론으로 바뀌었다는 판정입니다.

    번호는 조각 순으로 이어 붙인 결론의 1 기반 번호입니다.
    """

    earlier: int
    later: int
    note: str
    """바뀐 경위를 한 문장으로 쓴 것입니다. 앞 결론 자리에 설명으로 남깁니다."""


@dataclass(frozen=True, slots=True)
class ReconciliationDraftDto:
    changes: tuple[ConclusionChangeDraftDto, ...]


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
