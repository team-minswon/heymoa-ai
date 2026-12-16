from typing import Literal, get_args

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.run_claims import RenewalOutcome, RunEvent

__all__ = ["Analysis", "AnalysisRunObserver"]

type Analysis = Literal["meeting"]


class AnalysisRunObserver:
    """분석 실행의 인수·busy·callback 재전송 같은 드문 사건과 임대 갱신을 셉니다."""

    def __init__(self, analysis: Analysis, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._analysis = analysis
        self._events = meter.create_counter("heymoa.analysis_run.event")
        for event in get_args(RunEvent.__value__):
            self._events.add(0, {"analysis": analysis, "event": event})
        self._renewals = meter.create_counter("heymoa.analysis_run.lease_renewal")
        self._renewal_interval = meter.create_histogram(
            "heymoa.analysis_run.lease_renewal.interval", unit="s"
        )
        for outcome in get_args(RenewalOutcome.__value__):
            self._renewals.add(0, {"analysis": analysis, "outcome": outcome})

    def report_event(self, event: RunEvent) -> None:
        self._events.add(1, {"analysis": self._analysis, "event": event})

    def report_renewal(self, outcome: RenewalOutcome, interval_seconds: float | None) -> None:
        """임대 갱신 결과를 셉니다.

        Args:
            outcome: 갱신 결과입니다. `failed` 는 쓰기가 오류로 돌아온 것, `timed_out` 은 확인
                시한까지 돌아오지 않은 것입니다.
            interval_seconds: 갱신했을 때 앞 성공 뒤로 지난 초입니다.
        """
        self._renewals.add(1, {"analysis": self._analysis, "outcome": outcome})
        if interval_seconds is not None:
            self._renewal_interval.record(interval_seconds, {"analysis": self._analysis})
