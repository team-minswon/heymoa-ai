from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "ApprovedCitationDraftDto",
    "DescriptionCitationDraftDto",
    "ProjectSummaryDraftDto",
    "SummaryStatementDraftDto",
    "DescriptionSourceDto",
    "ApprovedSourceDto",
    "SummarySection",
    "SummaryStatementDto",
    "ProjectSummaryDto",
]


@dataclass(frozen=True, slots=True)
class DescriptionSourceDto:
    revision: int

    def __post_init__(self) -> None:
        if self.revision < 0:
            raise ValueError("설명 출처 revision은 음수일 수 없습니다")


@dataclass(frozen=True, slots=True)
class ApprovedSourceDto:
    item: ApprovedReferenceDto
    evidence: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        # **두 갈래를 가른다.** 한 문장이 덮으면 로그가 어느 쪽인지 못 답한다 (APP-683).
        # 중복은 어댑터가 접어서 오므로 여기 닿으면 우리 코드의 버그다
        if not self.evidence:
            raise ValueError("승인항목 설명의 근거가 비어 있습니다")
        if len(self.evidence) != len(set(self.evidence)):
            raise ValueError("승인항목 설명의 근거가 중복입니다")


class SummarySection(StrEnum):
    PURPOSE_SCOPE = "PURPOSE_SCOPE"
    CONCEPTS = "CONCEPTS"
    DIRECTION = "DIRECTION"
    OPEN_QUESTIONS = "OPEN_QUESTIONS"


@dataclass(frozen=True, slots=True)
class SummaryStatementDto:
    section: SummarySection
    title: str
    explanation: str
    sources: tuple[DescriptionSourceDto | ApprovedSourceDto, ...]

    def __post_init__(self) -> None:
        # **세 갈래를 가른다.** 한 문장이 덮으면 로그가 어느 쪽인지 못 답한다 (APP-683)
        if not self.title.strip():
            raise ValueError("요약 문장의 제목이 비어 있습니다")
        if not self.explanation.strip():
            raise ValueError("요약 문장의 본문이 비어 있습니다")
        if not self.sources:
            raise ValueError("요약 문장의 출처가 비어 있습니다")


@dataclass(frozen=True, slots=True)
class ProjectSummaryDto:
    statements: tuple[SummaryStatementDto, ...]
    criteria: str
    unavailable_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.criteria.strip():
            raise ValueError("요약 생성 기준이 필요합니다")
        if self.unavailable_reason is None:
            if not self.statements:
                raise ValueError("요약 근거가 없으면 요약 불가 사유를 남겨야 합니다")
        elif self.statements or not self.unavailable_reason.strip():
            raise ValueError("요약 불가는 설명 대신 사유를 남겨야 합니다")


@dataclass(frozen=True, slots=True)
class DescriptionCitationDraftDto:
    """모델이 적은 원본 설명 인용입니다. 입력과 맞는지는 아직 모릅니다."""

    revision: int


@dataclass(frozen=True, slots=True)
class ApprovedCitationDraftDto:
    """모델이 적은 승인항목 인용입니다. 번호는 모델 입력의 번호표 번호입니다."""

    number: int
    revision: int
    evidence: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SummaryStatementDraftDto:
    section: SummarySection
    title: str
    explanation: str
    sources: tuple[DescriptionCitationDraftDto | ApprovedCitationDraftDto, ...]


@dataclass(frozen=True, slots=True)
class ProjectSummaryDraftDto:
    """출처를 되돌리기 전의 모델 출력입니다."""

    statements: tuple[SummaryStatementDraftDto, ...]
    criteria: str
    unavailable_reason: str | None
