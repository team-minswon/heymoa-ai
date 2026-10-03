from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from heymoa.application.dto.project_analysis.summary import (
    ApprovedCitationDraftDto,
    DescriptionCitationDraftDto,
    ProjectSummaryDraftDto,
    SummarySection,
    SummaryStatementDraftDto,
)

__all__ = ["ApprovedOnlySummaryOutput", "SummaryOutput"]


class SummaryOutputBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DescriptionOutput(SummaryOutputBase):
    type: Literal["DESCRIPTION"]
    revision: StrictInt = Field(description="입력 원본 설명의 description_revision입니다.")


class ApprovedOutput(SummaryOutputBase):
    type: Literal["APPROVED"]
    number: StrictInt
    revision: StrictInt
    evidence: list[StrictInt] = Field(
        min_length=1,
        description=(
            "이 승인항목에 속한 project.evidence 번호입니다. 최소 하나가 필요합니다. "
            "evidence 가 빈 승인항목은 인용하지 않습니다."
        ),
    )


class StatementOutput(SummaryOutputBase):
    """section 은 목적·범위, 핵심 개념, 현재 방향, 미해결 쟁점 중 설명할 영역입니다."""

    section: SummarySection
    title: str
    explanation: str
    sources: Sequence[DescriptionOutput | ApprovedOutput] = Field(
        min_length=1,
        description="설명을 뒷받침하는 원본 설명 또는 현재 승인항목의 출처입니다. 최소 하나가 필요합니다.",
    )


class SummaryOutput(SummaryOutputBase):
    statements: Sequence[StatementOutput]
    criteria: str
    unavailable_reason: str | None = Field(
        description="문장이 있으면 null, statements가 비었으면 근거 부족 사유입니다."
    )

    def to_draft(self) -> ProjectSummaryDraftDto:
        """모델 출력을 안쪽 말로 옮깁니다. 출처를 입력과 맞추는 일은 `to_summary_reading` 이 합니다."""
        return ProjectSummaryDraftDto(
            tuple(
                SummaryStatementDraftDto(
                    item.section,
                    item.title,
                    item.explanation,
                    tuple(_to_citation(value) for value in item.sources),
                )
                for item in self.statements
            ),
            self.criteria,
            self.unavailable_reason,
        )


def _to_citation(
    value: DescriptionOutput | ApprovedOutput,
) -> DescriptionCitationDraftDto | ApprovedCitationDraftDto:
    if isinstance(value, DescriptionOutput):
        return DescriptionCitationDraftDto(value.revision)
    return ApprovedCitationDraftDto(value.number, value.revision, tuple(value.evidence))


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
