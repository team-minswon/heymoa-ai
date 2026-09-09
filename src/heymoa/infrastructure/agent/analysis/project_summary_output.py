from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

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
    revision: StrictInt = Field(description="입력 원본 설명의 description_revision입니다.")


class ApprovedOutput(SummaryValue):
    type: Literal["APPROVED"]
    number: StrictInt
    revision: StrictInt
    evidence: list[StrictInt] = Field(description="이 승인항목에 속한 project.evidence 번호입니다.")


class StatementOutput(SummaryValue):
    section: SummarySection = Field(
        description="목적·범위, 핵심 개념, 현재 방향, 미해결 쟁점 중 설명할 영역입니다."
    )
    title: str
    explanation: str
    sources: list[DescriptionOutput | ApprovedOutput] = Field(
        description="설명을 뒷받침하는 원본 설명 또는 현재 승인항목의 출처입니다."
    )


class SummaryOutput(SummaryValue):
    statements: list[StatementOutput]
    criteria: str
    unavailable_reason: str | None = Field(
        description="문장이 있으면 null, statements가 비었으면 근거 부족 사유입니다."
    )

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
