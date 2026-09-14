from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import (
    ApprovedSource,
    ProjectSummary,
    SummarySection,
    SummaryStatement,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.project_references import validate_project_summary
from tests.unit.application.project_analysis import test_values as values

snapshot = values.snapshot


@pytest.fixture
def inputs(snapshot: ProjectSnapshot) -> ProjectInput:
    return ProjectInput(snapshot)


def test_이력_항목을_현재_요약의_근거로_승격하지_않습니다(snapshot: ProjectSnapshot) -> None:
    source = ApprovedSource(snapshot.items[0].reference, (Tsid(1),))
    result = ProjectSummary(
        (SummaryStatement(SummarySection.DIRECTION, "방향", "이전 방향", (source,)),), "기준"
    )
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    with pytest.raises(ValueError, match="현재 입력"):
        validate_project_summary(changed, result)
