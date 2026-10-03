from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ProjectInputDto, ProjectSnapshotDto
from heymoa.application.dto.project_analysis.summary import (
    ApprovedCitationDraftDto,
    ProjectSummaryDraftDto,
    SummarySection,
    SummaryStatementDraftDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.project_analysis.references import (
    resolve_approved_citation,
    to_summary_reading,
)
from tests.unit.application.project_analysis import test_values as values

snapshot = values.snapshot


@pytest.fixture
def inputs(snapshot: ProjectSnapshotDto) -> ProjectInputDto:
    return ProjectInputDto(snapshot)


def test_이력_항목을_현재_요약의_근거로_승격하지_않습니다(snapshot: ProjectSnapshotDto) -> None:
    """이력 항목은 번호표에 없어서 둘째 번호가 비어 있습니다."""
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    with pytest.raises(ValueError, match="번호"):
        resolve_approved_citation(changed, 2, 1, (1,))


def test_입력과_어긋난_인용만_버리고_사유를_남깁니다(snapshot: ProjectSnapshotDto) -> None:
    draft = ProjectSummaryDraftDto(
        (
            SummaryStatementDraftDto(
                SummarySection.DIRECTION,
                "섞인 문장",
                "설명",
                (ApprovedCitationDraftDto(1, 1, (1,)), ApprovedCitationDraftDto(2, 999, (1,))),
            ),
        ),
        "원본",
        None,
    )

    reading = to_summary_reading(snapshot, draft)

    assert (len(reading.result.statements[0].sources), reading.dropped) == (
        1,
        ("승인항목 revision이 모델 입력과 다릅니다",),
    )


def test_다른_항목의_근거를_빌린_인용은_받치지_않는_인용으로_셉니다(
    snapshot: ProjectSnapshotDto,
) -> None:
    other = replace(snapshot.evidence[0], id=Tsid(10))
    split = replace(
        snapshot,
        items=(snapshot.items[0], replace(snapshot.items[1], evidence=(other.id,))),
        relations=(),
        evidence=(*snapshot.evidence, other),
    )
    draft = ProjectSummaryDraftDto(
        (
            SummaryStatementDraftDto(
                SummarySection.DIRECTION,
                "섞인 문장",
                "설명",
                (ApprovedCitationDraftDto(1, 1, (1,)), ApprovedCitationDraftDto(1, 1, (2,))),
            ),
        ),
        "원본",
        None,
    )

    assert to_summary_reading(split, draft).unsupported == 1
