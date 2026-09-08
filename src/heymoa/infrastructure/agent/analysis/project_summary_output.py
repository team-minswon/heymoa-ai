from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictInt

from heymoa.application.dto.project_analysis.input import ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    DescriptionSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)
from heymoa.application.services.project_references import (
    resolve_approved,
    resolve_project_evidence,
)

__all__ = ["SummaryOutput"]


class SummaryValue(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DescriptionOutput(SummaryValue):
    type: Literal["DESCRIPTION"]
    revision: StrictInt


class ApprovedOutput(SummaryValue):
    type: Literal["APPROVED"]
    number: StrictInt
    revision: StrictInt
    evidence: list[StrictInt]


class StatementOutput(SummaryValue):
    section: SummarySection
    title: str
    explanation: str
    sources: list[DescriptionOutput | ApprovedOutput]


class SummaryOutput(SummaryValue):
    statements: list[StatementOutput]
    criteria: str
    unavailable_reason: str | None

    def to_result(self, project: ProjectSnapshot) -> ProjectSummary:
        return ProjectSummary(
            tuple(
                SummaryStatement(
                    item.section,
                    item.title,
                    item.explanation,
                    tuple(_source(project, source) for source in item.sources),
                )
                for item in self.statements
            ),
            self.criteria,
            self.unavailable_reason,
        )


def _source(
    project: ProjectSnapshot, value: DescriptionOutput | ApprovedOutput
) -> DescriptionSource | ApprovedSource:
    if isinstance(value, DescriptionOutput):
        return DescriptionSource(value.revision)
    return ApprovedSource(
        resolve_approved(project, value.number, value.revision),
        resolve_project_evidence(project, tuple(value.evidence)),
    )
