from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from heymoa.application.dto.project_analysis.input import ApprovedReference, ProjectSnapshot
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
        description=(
            "이 승인항목에 속한 project.evidence 번호입니다. 최소 하나가 필요합니다. "
            "evidence 가 빈 승인항목은 인용하지 않습니다."
        ),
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
        # **근거 0개 승인항목의 출처는 뺀다.** 입력은 빈 근거를 허용하는데 출처는 근거를 하나 이상
        # 요구해서, 모델은 그 항목을 인용할 때 남의 근거 번호를 빌려 온다. 받쳐 줄 출처가 하나도
        # 안 남은 문장만 버린다
        citable = {item.reference for item in project.current_items if item.evidence}
        statements = []
        for item in self.statements:
            sources = tuple(
                _source(project, source)
                for source in item.sources
                if _citable(project, source, citable)
            )
            if sources:
                statements.append(
                    SummaryStatement(item.section, item.title, item.explanation, sources)
                )
        return ProjectSummary(
            tuple(statements),
            self.criteria,
            # **문장이 있으면 사유는 버린다.** 모델은 설명 없는 프로젝트에서 사유 칸에 「목적은 확정
            # 못 한다」 같은 단서를 적는다. 문장은 출처 검증을 따로 받는다
            None if statements else self.unavailable_reason,
        )


def _citable(
    project: ProjectSnapshot,
    value: DescriptionOutput | ApprovedOutput,
    citable: set[ApprovedReference],
) -> bool:
    if isinstance(value, DescriptionOutput):
        return True
    return resolve_approved(project, value.number, value.revision) in citable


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
