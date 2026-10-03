from dataclasses import dataclass
from typing import Literal

from heymoa.application.dto.project_analysis.summary import ApprovedSourceDto, DescriptionSourceDto
from heymoa.application.identifiers.tsid import Tsid

type KnowledgeSummaryStatus = Literal[
    "NOT_REQUESTED", "GENERATING", "SUCCEEDED", "UNAVAILABLE", "FAILED"
]


@dataclass(frozen=True, slots=True)
class KnowledgeStatementDto:
    section: str
    title: str
    explanation: str
    sources: tuple[DescriptionSourceDto | ApprovedSourceDto, ...]


@dataclass(frozen=True, slots=True)
class KnowledgeSummaryGenerationDto:
    request_id: Tsid
    description_revision: int
    approval_version: int
    error: str | None
    unavailable_reason: str | None


@dataclass(frozen=True, slots=True)
class KnowledgeSummaryResultDto:
    request_id: Tsid
    run_id: Tsid
    version: Tsid
    input_version: str
    description_revision: int
    approval_version: int
    criteria: str
    statements: tuple[KnowledgeStatementDto, ...]


@dataclass(frozen=True, slots=True)
class KnowledgeSummaryDto:
    project_id: Tsid
    description_revision: int
    approval_version: int
    status: KnowledgeSummaryStatus
    generation: KnowledgeSummaryGenerationDto | None
    result: KnowledgeSummaryResultDto | None
    stale: bool | None
