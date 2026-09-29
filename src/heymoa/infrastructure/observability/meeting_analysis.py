from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.run import MeetingRun

__all__ = ["MeetingAnalysisObserver"]


class MeetingAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._regions = meter.create_counter("heymoa.meeting_analysis.region")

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
