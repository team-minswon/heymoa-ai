import logging

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary, UnitFailure
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingAnalysisObserver"]

logger = logging.getLogger(__name__)


class MeetingAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._regions = meter.create_counter("heymoa.meeting_analysis.region")
        self._agenda_fallbacks = meter.create_counter("heymoa.meeting_analysis.agenda_fallback")
        self._agenda_dropped = meter.create_counter("heymoa.meeting_analysis.agenda_dropped")
        self._region_duration = meter.create_histogram(
            "heymoa.meeting_analysis.region.duration", unit="s"
        )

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

    def report_region_node(
        self, region: AnalysisRegion, seconds: float, outcome: RegionSuccess[object] | RegionFailure
    ) -> None:
        """영역 노드 하나가 걸린 시간을 결과 사유와 함께 남깁니다. 영역이 함께 돌아 합이 한 판보다 깁니다."""
        code = outcome.code if isinstance(outcome, RegionFailure) else "none"
        self._region_duration.record(seconds, {"region": region.value, "code": code})

    def report_agenda_summary(self, run_id: Tsid, summary: AgendaSummary) -> None:
        """안건 요약에서 대체 결과로 채워진 단위를 단계와 사유로, 버린 모델 출력 항목을 단계로 셉니다.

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
        drops = {
            "segmentation": summary.dropped.segmentation,
            "reading": summary.dropped.reading,
            "synthesis": summary.dropped.synthesis,
        }
        for stage, count in drops.items():
            if count:
                self._agenda_dropped.add(count, {"stage": stage})
        if fallbacks or summary.split_conclusions or any(drops.values()):
            logger.info(
                "회의 안건 요약 대체: run_id=%s fallbacks=%s readings=%d split_conclusions=%d "
                "dropped=%s",
                run_id,
                ",".join(f"{stage}:{failure.value}" for stage, failure in fallbacks) or "none",
                len(summary.readings),
                summary.split_conclusions,
                ",".join(f"{stage}:{count}" for stage, count in drops.items() if count) or "none",
            )
