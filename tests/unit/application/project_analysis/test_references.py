from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.services.project_references import resolve_approved_citation
from tests.unit.application.project_analysis import test_values as values

snapshot = values.snapshot


@pytest.fixture
def inputs(snapshot: ProjectSnapshot) -> ProjectInput:
    return ProjectInput(snapshot)


def test_이력_항목을_현재_요약의_근거로_승격하지_않습니다(snapshot: ProjectSnapshot) -> None:
    """이력 항목은 번호표에 없어서 둘째 번호가 비어 있습니다."""
    changed = replace(
        snapshot, items=(replace(snapshot.items[0], current=False), snapshot.items[1])
    )
    with pytest.raises(ValueError, match="번호"):
        resolve_approved_citation(changed, 2, 1, (1,))
