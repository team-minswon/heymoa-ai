from collections.abc import Sequence
from dataclasses import dataclass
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
    resolve_approved_citation,
    resolve_description_citation,
)

__all__ = ["ApprovedOnlySummaryOutput", "SummaryOutput", "SummaryReading"]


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

    def to_reading(self, project: ProjectSnapshot) -> "SummaryReading":
        """출처를 하나씩 되돌려 요약으로 바꿉니다. 입력과 어긋난 인용은 그것만 버립니다.

        받쳐 줄 출처가 하나도 안 남은 문장만 버립니다. **남은 문장이 없고 거절한 인용이 있으면**
        첫 거절 사유로 올립니다 — 빈 결과를 성공으로 세지 않습니다.

        Raises:
            ValueError: 남은 문장이 없고 입력과 어긋난 인용이 있었습니다.
        """
        statements = []
        dropped: list[str] = []
        rejected: list[ValueError] = []
        for item in self.statements:
            sources = []
            for value in item.sources:
                try:
                    source = _source(project, value)
                except ValueError as error:
                    rejected.append(error)
                    dropped.append(str(error))
                    continue
                if source is None:
                    dropped.append(_UNCITABLE)
                else:
                    sources.append(source)
            if sources:
                statements.append(
                    SummaryStatement(item.section, item.title, item.explanation, tuple(sources))
                )
        if rejected and not statements:
            raise rejected[0]
        result = ProjectSummary(
            tuple(statements),
            self.criteria,
            # **문장이 있으면 사유는 버린다.** 모델은 설명 없는 프로젝트에서 사유 칸에 「목적은 확정
            # 못 한다」 같은 단서를 적는다. 문장은 출처 검증을 따로 받는다
            None if statements else self.unavailable_reason,
        )
        return SummaryReading(result, tuple(dropped))


@dataclass(frozen=True, slots=True)
class SummaryReading:
    result: ProjectSummary
    dropped: tuple[str, ...]
    """버린 인용마다 사유 하나입니다. 사유는 고정 문자열이라 모델이 쓴 글이 안 실립니다."""


_UNCITABLE = "근거 없는 승인항목을 인용했습니다"


def _source(
    project: ProjectSnapshot, value: DescriptionOutput | ApprovedOutput
) -> DescriptionSource | ApprovedSource | None:
    if isinstance(value, DescriptionOutput):
        return resolve_description_citation(project, value.revision)
    return resolve_approved_citation(project, value.number, value.revision, tuple(value.evidence))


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
