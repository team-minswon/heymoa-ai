from dataclasses import replace

import pytest

from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_analysis.comparison import (
    ApprovedUpdate,
    NewApproval,
    ProjectComparison,
    ReviewSupport,
)
from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.dto.project_analysis.summary import (
    DescriptionSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)
from heymoa.application.identifiers.tsid import Tsid


def test_대체는_이전_유효성_해제와_새_승인_의도를_함께_보존합니다() -> None:
    support = ReviewSupport(ReviewReference(Tsid(1), 1), (Tsid(2),))
    update = ApprovedUpdate(ApprovedReference(Tsid(3), 1), (support,), current=False)
    result = ProjectComparison((), (update,), (NewApproval(support),))
    assert (result.updates[0].current, result.additions[0].source.item) == (False, support.item)


def test_재언급_근거를_새_항목으로도_승인하지_않습니다() -> None:
    support = ReviewSupport(ReviewReference(Tsid(1), 1), (Tsid(2),))
    update = ApprovedUpdate(ApprovedReference(Tsid(3), 1), (support,))
    with pytest.raises(ValueError, match="재언급"):
        ProjectComparison((), (update,), (NewApproval(support),))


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
