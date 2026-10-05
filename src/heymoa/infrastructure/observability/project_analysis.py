import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.project_analysis.job import ProjectPurpose
from heymoa.application.dto.project_analysis.report import ProjectStageReportDto
from heymoa.application.dto.project_analysis.run import ProjectRunConflictError

logger = logging.getLogger(__name__)


class ProjectAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._stages = meter.create_counter("heymoa.project_analysis.stage")
        self._duration = meter.create_histogram("heymoa.project_analysis.stage.duration", unit="ms")
        # 종료 정리(release)는 드문 사건이라 계열을 0 으로 먼저 둡니다. 첫 사건 때 생기면 increase() 가 놓칩니다.
        for purpose in ProjectPurpose:
            for outcome, error_type in (
                ("success", "none"),
                ("failure", ProjectRunConflictError.__name__),
            ):
                self._stages.add(
                    0,
                    {
                        "purpose": purpose.value,
                        "stage": "release",
                        "outcome": outcome,
                        "error_type": error_type,
                    },
                )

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
