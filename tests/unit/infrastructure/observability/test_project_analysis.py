from unittest.mock import Mock

from opentelemetry.metrics import Meter

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.report import ProjectStageReportDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.observability.project_analysis import ProjectAnalysisObserver


def test_실행_ID는_지표_라벨에_넣지_않습니다() -> None:
    meter = Mock(spec=Meter)
    observer = ProjectAnalysisObserver(meter)
    observer.report_stage(
        ProjectStageReportDto(
            ProjectPurpose.CONCEPT_SUMMARY,
            "callback",
            Tsid(100),
            "failure",
            "HTTPStatusError",
            12.5,
        )
    )
    attributes = {
        "purpose": "CONCEPT_SUMMARY",
        "stage": "callback",
        "outcome": "failure",
        "error_type": "HTTPStatusError",
    }
    meter.create_counter.return_value.add.assert_called_once_with(1, attributes)
    meter.create_histogram.return_value.record.assert_called_once_with(12.5, attributes)
