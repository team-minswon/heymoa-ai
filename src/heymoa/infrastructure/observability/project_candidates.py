"""프로젝트 대비 도착 항목 모으기의 결과를 지표와 로그로 남깁니다."""

import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.application.services.failure_sites import failure_where

__all__ = ["ProjectCandidatesObserver"]

logger = logging.getLogger(__name__)


class ProjectCandidatesObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._collections = selected.create_counter("heymoa.project_candidates.collect")

    def report_collection(self, report: TargetCollectionReportDto) -> None:
        try:
            self._report(report)
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "프로젝트 대비 모으기 지표를 남기지 못했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )

    def _report(self, report: TargetCollectionReportDto) -> None:
        attributes = {"outcome": report.outcome, "error_type": report.error_type or "none"}
        self._collections.add(1, attributes)
        logger.info(
            "프로젝트 대비 도착 항목 모음: outcome=%s error_type=%s elapsed_ms=%.1f "
            "proposals=%d measured=%d eligible=%d sources=%d candidates=%d targets=%d",
            report.outcome,
            attributes["error_type"],
            report.elapsed_ms,
            report.proposals,
            report.measured,
            report.eligible,
            report.sources,
            report.candidates,
            report.targets,
        )
