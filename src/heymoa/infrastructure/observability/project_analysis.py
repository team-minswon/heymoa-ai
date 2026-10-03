import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.project_analysis.report import ProjectStageReportDto

logger = logging.getLogger(__name__)


class ProjectAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._stages = meter.create_counter("heymoa.project_analysis.stage")
        self._duration = meter.create_histogram("heymoa.project_analysis.stage.duration", unit="ms")

    def report_stage(self, report: ProjectStageReportDto) -> None:
        attributes = {
            "purpose": report.purpose.value,
            "stage": report.stage,
            "outcome": report.outcome,
            "error_type": report.error_type or "none",
        }
        self._stages.add(1, attributes)
        self._duration.record(report.elapsed_ms, attributes)
        logger.info(
            "프로젝트 분석 단계: run_id=%s purpose=%s stage=%s outcome=%s error_type=%s elapsed_ms=%.3f",
            report.run_id or "none",
            report.purpose.value,
            report.stage,
            report.outcome,
            report.error_type or "none",
            report.elapsed_ms,
        )
