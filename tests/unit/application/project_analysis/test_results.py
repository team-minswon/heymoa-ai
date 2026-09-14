from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.summary import (
    DescriptionSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)


def test_원본_설명만으로_요약할_수_있고_이전_요약을_출처로_만들지_않습니다() -> None:
    statement = SummaryStatement(
        SummarySection.PURPOSE_SCOPE, "목적", "원본 설명의 범위", (DescriptionSource(3),)
    )
    summary = ProjectSummary((statement,), "원본 설명·승인본")
    assert summary.statements[0].sources == (DescriptionSource(3),)


def test_요약_불가는_빈_성공이나_설명과_동시에_반환하지_않습니다() -> None:
    unavailable = ProjectSummary((), "원본 설명·승인본", "원본 근거 없음")
    with pytest.raises(ValueError, match="사유"):
        replace(unavailable, unavailable_reason=None)
