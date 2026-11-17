import logging
from typing import get_args

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto, UnitFailure
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.meeting_execution_service import ReleaseOutcome

__all__ = ["MeetingAnalysisObserver"]

logger = logging.getLogger(__name__)


_CONFLICT_CODES = ("MEETING_ANALYSIS_CONFLICT",)
"""server 가 회의 분석 callback 409 에 싣는 코드입니다. 다른 코드는 `OTHER` 로 셉니다."""
_OTHER_CODE = "OTHER"


_LINK_STAGES = ("link_candidate", "link_verify", "agenda_embedding", "agenda_link")
"""회의 간 연결 그래프(`link_graph`)가 실패를 세는 호출 자리입니다."""


class MeetingAnalysisObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        meter = meter or metrics.get_meter(__name__)
        self._regions = meter.create_counter("heymoa.meeting_analysis.region")
        self._agenda_fallbacks = meter.create_counter("heymoa.meeting_analysis.agenda_fallback")
        self._agenda_dropped = meter.create_counter("heymoa.meeting_analysis.agenda_dropped")
        self._region_duration = meter.create_histogram(
            "heymoa.meeting_analysis.region.duration", unit="s"
        )
        self._agenda_units = meter.create_counter("heymoa.meeting_analysis.agenda_unit")
        self._releases = meter.create_counter("heymoa.meeting_analysis.release")
        for outcome in get_args(ReleaseOutcome.__value__):
            self._releases.add(0, {"outcome": outcome})
        self._link_failures = meter.create_counter("heymoa.meeting_analysis.link_failure")
        for stage in _LINK_STAGES:
            self._link_failures.add(0, {"stage": stage})
        self._callback_conflicts = meter.create_counter("heymoa.meeting_analysis.callback_conflict")
        for status in ("RUNNING", "TERMINAL"):
            for code in (*_CONFLICT_CODES, _OTHER_CODE):
                self._callback_conflicts.add(0, {"status": status, "code": code})

    def report_release(self, outcome: ReleaseOutcome) -> None:
        """종료 정리가 어떻게 끝났는지 셉니다. `conflict` 는 다른 실행이 인수한 뒤라 손대지 않은 경우입니다."""
        self._releases.add(1, {"outcome": outcome})

    def report_link_failure(self, stage: str) -> None:
        """회의 간 연결 호출 하나가 실패해 그 연결이 빠진 횟수를 셉니다."""
        self._link_failures.add(1, {"stage": stage})

    def report_callback_conflict(self, status: str, code: str | None) -> None:
        """server 가 409 로 받지 않은 callback 을 상태(`RUNNING`·`TERMINAL`)와 오류 코드별로 셉니다."""
        label = code if code in _CONFLICT_CODES else _OTHER_CODE
        self._callback_conflicts.add(1, {"status": status, "code": label})

    def report_regions(self, run: MeetingAnalysisRunDto) -> None:
        """종결한 판의 영역마다 생성 결과를 셉니다. 걸린 규칙은 로그로 남깁니다."""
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
        self,
        region: AnalysisRegion,
        seconds: float,
        outcome: RegionSuccessDto[object] | RegionFailureDto,
    ) -> None:
        """영역 노드 하나에 걸린 시간을 결과 사유와 함께 남깁니다."""
        code = outcome.code if isinstance(outcome, RegionFailureDto) else "none"
        self._region_duration.record(seconds, {"region": region.value, "code": code})

    def report_agenda_summary(self, run_id: Tsid, summary: AgendaSummaryDto) -> None:
        """안건 요약의 단계별 단위 수, 대체 결과로 채운 단위, 버린 모델 출력 항목을 셉니다."""
        stages = (
            ("segmentation", (summary.segmentation,)),
            ("reading", summary.readings),
            ("overview", (summary.overview,)),
        )
        fallbacks: list[tuple[str, UnitFailure]] = [
            (stage, failure)
            for stage, failures in stages
            for failure in failures
            if failure is not None
        ]
        for stage, units in (
            ("segmentation", 1),
            ("reading", len(summary.readings)),
            ("overview", 1),
        ):
            self._agenda_units.add(units, {"stage": stage})
        for stage, failure in fallbacks:
            self._agenda_fallbacks.add(1, {"stage": stage, "code": failure.value})
        if summary.dropped_readings:
            self._agenda_dropped.add(summary.dropped_readings, {"stage": "reading"})
        if fallbacks or summary.dropped_readings:
            logger.info(
                "회의 안건 요약 대체: run_id=%s fallbacks=%s readings=%d dropped_readings=%d",
                run_id,
                ",".join(f"{stage}:{failure.value}" for stage, failure in fallbacks) or "none",
                len(summary.readings),
                summary.dropped_readings,
            )
