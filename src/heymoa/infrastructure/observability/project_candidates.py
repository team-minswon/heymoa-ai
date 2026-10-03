"""프로젝트 대비 도착 항목 모으기의 관측입니다. 문턱·후보 상한·다시 모으기 상한의 작동이 분포로 남습니다."""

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
        self._recollections = selected.create_histogram("heymoa.project_candidates.recollections")
        self._duration = selected.create_histogram("heymoa.project_candidates.duration", unit="ms")
        self._counts = {
            name: selected.create_histogram(f"heymoa.project_candidates.{name}")
            for name in ("proposals", "measured", "eligible", "candidates", "targets")
        }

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
        self._recollections.record(report.recollections, attributes)
        self._duration.record(report.elapsed_ms, attributes)
        # 실패·취소면 쌍의 수가 없습니다. 0 을 분포에 섞지 않습니다.
        if report.outcome == "success":
            for name, histogram in self._counts.items():
                histogram.record(getattr(report, name), attributes)
        logger.info(
            "프로젝트 대비 도착 항목 모음: outcome=%s error_type=%s recollections=%d elapsed_ms=%.1f "
            "proposals=%d measured=%d eligible=%d candidates=%d targets=%d",
            report.outcome,
            attributes["error_type"],
            report.recollections,
            report.elapsed_ms,
            report.proposals,
            report.measured,
            report.eligible,
            report.candidates,
            report.targets,
        )
