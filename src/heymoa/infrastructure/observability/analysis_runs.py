from typing import Literal, get_args

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.services.run_claims import RunEvent

__all__ = ["Analysis", "AnalysisRunObserver"]

type Analysis = Literal["meeting", "project"]


class AnalysisRunObserver:
    """회의·프로젝트 실행의 드문 사건을 한 지표로 셉니다(APP-872). 인수·busy·callback 재전송입니다.

    계열은 만들 때 0 으로 먼저 둡니다. 첫 사건 때 생기면 `increase()` 가 그 표본을 놓쳐 14일간
    0건이 「없음」인지 「관측 못 함」인지 가릴 수 없습니다.
    """

    def __init__(self, analysis: Analysis, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._analysis = analysis
        self._events = meter.create_counter("heymoa.analysis_run.event")
        for event in get_args(RunEvent.__value__):
            self._events.add(0, {"analysis": analysis, "event": event})

    def report_event(self, event: RunEvent) -> None:
        self._events.add(1, {"analysis": self._analysis, "event": event})
