from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "DescriptionSource",
    "ApprovedSource",
    "SummarySection",
    "SummaryStatement",
    "ProjectSummary",
]


@dataclass(frozen=True, slots=True)
class DescriptionSource:
    revision: int

    def __post_init__(self) -> None:
        if self.revision < 0:
            raise ValueError("설명 출처 revision은 음수일 수 없습니다")


@dataclass(frozen=True, slots=True)
class ApprovedSource:
    item: ApprovedReference
    evidence: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if not self.evidence or len(self.evidence) != len(set(self.evidence)):
            raise ValueError("승인항목 설명에는 중복 없는 실제 근거가 필요합니다")


class SummarySection(StrEnum):
    PURPOSE_SCOPE = "PURPOSE_SCOPE"
    CONCEPTS = "CONCEPTS"
    DIRECTION = "DIRECTION"
    OPEN_QUESTIONS = "OPEN_QUESTIONS"


@dataclass(frozen=True, slots=True)
class SummaryStatement:
    section: SummarySection
    title: str
    explanation: str
    sources: tuple[DescriptionSource | ApprovedSource, ...]

    def __post_init__(self) -> None:
        if not self.title.strip() or not self.explanation.strip() or not self.sources:
            raise ValueError("프로젝트 설명에는 제목·본문과 원본 출처가 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectSummary:
    statements: tuple[SummaryStatement, ...]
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
