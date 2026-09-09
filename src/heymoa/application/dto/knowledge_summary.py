from dataclasses import dataclass
from typing import Literal

from heymoa.application.dto.project_analysis.summary import ApprovedSource, DescriptionSource
from heymoa.application.identifiers.tsid import Tsid

type KnowledgeSummaryStatus = Literal[
    "NOT_REQUESTED", "GENERATING", "SUCCEEDED", "UNAVAILABLE", "FAILED"
]


@dataclass(frozen=True, slots=True)
class KnowledgeStatement:
    section: str
    title: str
    explanation: str
    sources: tuple[DescriptionSource | ApprovedSource, ...]


@dataclass(frozen=True, slots=True)
class KnowledgeSummaryGeneration:
    request_id: Tsid
    description_revision: int
    approval_version: int
    error: str | None
    unavailable_reason: str | None


@dataclass(frozen=True, slots=True)
class KnowledgeSummaryResult:
    request_id: Tsid
    run_id: Tsid
    version: Tsid
    input_version: str
    description_revision: int
    approval_version: int
    criteria: str
    statements: tuple[KnowledgeStatement, ...]


@dataclass(frozen=True, slots=True)
class KnowledgeSummary:
    project_id: Tsid
    description_revision: int
    approval_version: int
    status: KnowledgeSummaryStatus
    generation: KnowledgeSummaryGeneration | None
    result: KnowledgeSummaryResult | None
    stale: bool | None
