from collections.abc import Sequence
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

__all__ = ["ApprovedOnlySummaryOutput", "SummaryOutput"]


class SummaryValue(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DescriptionOutput(SummaryValue):
    type: Literal["DESCRIPTION"]
    revision: StrictInt = Field(description="입력 원본 설명의 description_revision입니다.")


class ApprovedOutput(SummaryValue):
    type: Literal["APPROVED"]
    number: StrictInt
    revision: StrictInt
    evidence: list[StrictInt] = Field(
        min_length=1,
        description="이 승인항목에 속한 project.evidence 번호입니다. 최소 하나가 필요합니다.",
    )


class StatementOutput(SummaryValue):
    """section 은 목적·범위, 핵심 개념, 현재 방향, 미해결 쟁점 중 설명할 영역입니다."""

    section: SummarySection
    title: str
    explanation: str
    sources: Sequence[DescriptionOutput | ApprovedOutput] = Field(
        min_length=1,
        description="설명을 뒷받침하는 원본 설명 또는 현재 승인항목의 출처입니다. 최소 하나가 필요합니다.",
    )


class SummaryOutput(SummaryValue):
    statements: Sequence[StatementOutput]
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
        # **중복은 접는다.** 같은 근거를 두 번 적은 것은 정보 손실이 아닌데, 거절하면 만들어진
        # 요약을 통째로 버려 사용자가 아무것도 못 본다. 순서는 모델이 적은 그대로 둔다 (APP-683)
        tuple(dict.fromkeys(resolve_project_evidence(project, tuple(value.evidence)))),
    )


class ApprovedOnlyStatementOutput(StatementOutput):
    sources: Sequence[ApprovedOutput] = Field(
        min_length=1,
        description="설명을 뒷받침하는 현재 승인항목의 출처입니다. 최소 하나가 필요합니다.",
    )


class ApprovedOnlySummaryOutput(SummaryOutput):
    """설명이 없는 프로젝트용. **설명 인용을 아예 제시하지 않는다.**

    제시하면 모델이 인용하고 검증이 반드시 거절한다 — 없는 설명을 인용하라고 권한 셈이다 (APP-675).
    """

    statements: Sequence[ApprovedOnlyStatementOutput]
