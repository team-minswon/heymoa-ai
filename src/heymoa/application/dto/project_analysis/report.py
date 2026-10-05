from dataclasses import dataclass
from typing import Literal

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ProjectStage", "ProjectStageReportDto"]

ProjectStage = Literal[
    "accept", "load", "start", "generation", "save_result", "interrupt", "callback", "release"
]


@dataclass(slots=True)
class ProjectStageReportDto:
    purpose: ProjectPurpose
    stage: ProjectStage
    run_id: Tsid | None = None
    outcome: Literal["success", "failure", "cancelled"] = "success"
    error_type: str | None = None
    elapsed_ms: float = 0
