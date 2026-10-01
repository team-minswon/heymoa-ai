import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_agenda_summary import AgendaSummary
from heymoa.application.services.meeting_units import UnitFailure

__all__ = ["MeetingAnalysisObserver"]

logger = logging.getLogger(__name__)


class MeetingAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._regions = meter.create_counter("heymoa.meeting_analysis.region")
        self._agenda_fallbacks = meter.create_counter("heymoa.meeting_analysis.agenda_fallback")

    def report_regions(self, run: MeetingRun) -> None:
        """종결한 판의 영역마다 하나를 더합니다. 걸린 규칙은 값이 많아 로그에만 둡니다.

        생성 결과만 셉니다. server 에 전달했는지는 큐 지표(`heymoa.queue.message`)가 셉니다.
        """
        for item in run.results:
            self._regions.add(
                1,
                {
                    "region": item.region.value,
                    "outcome": "succeeded" if item.failure is None else "failed",
                    "code": "none" if item.failure is None else item.failure.code,
                },
            )

    def report_agenda_summary(self, run_id: Tsid, summary: AgendaSummary) -> None:
        """안건 요약에서 대체 결과로 채워진 단위를 단계와 사유로 셉니다.

        대체돼도 SUMMARY 영역은 성공이라 영역 지표에는 안 보입니다. 결론이 갈린 안건 수는 로그에만 둡니다.
        """
        stages = (
            ("segmentation", (summary.segmentation,)),
            ("reading", summary.readings),
            ("synthesis", (summary.synthesis,)),
        )
        fallbacks: list[tuple[str, UnitFailure]] = [
            (stage, failure)
            for stage, failures in stages
            for failure in failures
            if failure is not None
        ]
        for stage, failure in fallbacks:
            self._agenda_fallbacks.add(1, {"stage": stage, "code": failure.value})
        if fallbacks or summary.split_conclusions:
            logger.info(
                "회의 안건 요약 대체: run_id=%s fallbacks=%s readings=%d split_conclusions=%d",
                run_id,
                ",".join(f"{stage}:{failure.value}" for stage, failure in fallbacks) or "none",
                len(summary.readings),
                summary.split_conclusions,
            )
