from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSourceDto,
    DescriptionSourceDto,
    ProjectSummaryDto,
    SummarySection,
    SummaryStatementDto,
)
from heymoa.application.identifiers.tsid import Tsid


def test_원본_설명만으로_요약할_수_있고_이전_요약을_출처로_만들지_않습니다() -> None:
    statement = SummaryStatementDto(
        SummarySection.PURPOSE_SCOPE, "목적", "원본 설명의 범위", (DescriptionSourceDto(3),)
    )
    summary = ProjectSummaryDto((statement,), "원본 설명·승인본")
    assert summary.statements[0].sources == (DescriptionSourceDto(3),)


def test_요약_불가는_빈_성공이나_설명과_동시에_반환하지_않습니다() -> None:
    unavailable = ProjectSummaryDto((), "원본 설명·승인본", "원본 근거 없음")
    with pytest.raises(ValueError, match="사유"):
        replace(unavailable, unavailable_reason=None)


def test_근거가_빈_것과_중복인_것을_다른_사유로_거절합니다() -> None:
    """한 문장이 두 갈래를 덮으면 로그가 어느 쪽인지 못 답합니다 (APP-683).

    형식 단계에서 이미 막히지만, 도메인은 자기 불변식을 계속 지킵니다 — 여기 닿으면
    우리 코드의 버그이고, 어느 쪽인지 로그가 말해야 합니다.
    """
    item = ApprovedReferenceDto(Tsid(4), 1)

    with pytest.raises(ValueError, match="비어 있습니다"):
        ApprovedSourceDto(item, ())
    with pytest.raises(ValueError, match="중복입니다"):
        ApprovedSourceDto(item, (Tsid(1), Tsid(1)))


def test_요약_문장의_제목_본문_출처를_다른_사유로_거절합니다() -> None:
    """한 문장이 세 갈래를 덮으면 로그가 어느 쪽인지 못 답합니다 (APP-683)."""
    source = DescriptionSourceDto(3)

    with pytest.raises(ValueError, match="제목이 비어"):
        SummaryStatementDto(SummarySection.CONCEPTS, " ", "본문", (source,))
    with pytest.raises(ValueError, match="본문이 비어"):
        SummaryStatementDto(SummarySection.CONCEPTS, "제목", " ", (source,))
    with pytest.raises(ValueError, match="출처가 비어"):
        SummaryStatementDto(SummarySection.CONCEPTS, "제목", "본문", ())
