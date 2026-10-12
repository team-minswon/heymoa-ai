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
from heymoa.infrastructure.observability.metrics import TurnMetrics

__all__ = ["MeetingAnalysisObserver"]

logger = logging.getLogger(__name__)


_CONFLICT_CODES = ("MEETING_ANALYSIS_CONFLICT",)
"""server 가 회의 분석 콜백 409 에 싣는 코드입니다. 정해진 영역과 다름 · 거절된 요청 · 출처 불일치가 모두 이 코드라
사유는 server 로그에만 있습니다. 계열 수를 묶으려고 나머지는 `OTHER` 로 셉니다."""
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
        self._call_tokens = meter.create_counter("heymoa.meeting_analysis.call.tokens")
        self._agenda_units = meter.create_counter("heymoa.meeting_analysis.agenda_unit")
        self._agenda_changed = meter.create_counter(
            "heymoa.meeting_analysis.agenda_changed_conclusion"
        )
        self._releases = meter.create_counter("heymoa.meeting_analysis.release")
        # 드문 사건이라 계열을 0 으로 먼저 둡니다. 첫 사건 때 생기면 increase() 가 그 표본을 놓칩니다.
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
        """종료 정리가 어떻게 끝났는지 셉니다. `conflict` 는 인수된 뒤라 남의 실행을 둔 것입니다."""
        self._releases.add(1, {"outcome": outcome})

    def report_link_failure(self, stage: str) -> None:
        """회의 간 연결 호출 하나가 실패해 그 연결이 빠진 것을 셉니다. RELATIONS 는 성공으로 나가 여기서만 보입니다."""
        self._link_failures.add(1, {"stage": stage})

    def report_callback_conflict(self, status: str, code: str | None) -> None:
        """server 가 받지 않은(409) 콜백을 그 상태(`RUNNING`·`TERMINAL`)와 오류 코드로 셉니다. 모르는 코드는 `OTHER` 입니다."""
        label = code if code in _CONFLICT_CODES else _OTHER_CODE
        self._callback_conflicts.add(1, {"status": status, "code": label})

    def report_regions(self, run: MeetingAnalysisRunDto) -> None:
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
        self,
        region: AnalysisRegion,
        seconds: float,
        outcome: RegionSuccessDto[object] | RegionFailureDto,
    ) -> None:
        """영역 노드 하나가 걸린 시간을 결과 사유와 함께 남깁니다. 영역이 함께 돌아 합이 한 판보다 깁니다."""
        code = outcome.code if isinstance(outcome, RegionFailureDto) else "none"
        self._region_duration.record(seconds, {"region": region.value, "code": code})

    def report_call(self, region: AnalysisRegion, call: str, metrics: TurnMetrics) -> None:
        """모델 호출 하나의 토큰을 종류별로 더합니다. 캐시 적중률은 `cache_read` ÷ `prefill` 입니다.

        호출마다 앞부분 캐시를 읽는지가 여기서만 갈립니다.
        """
        kinds = {
            "prefill": metrics.prefill_tokens,
            "cache_read": metrics.cache_read_tokens,
            "cache_write": metrics.cache_write_tokens,
            "output": metrics.output_tokens,
        }
        for kind, count in kinds.items():
            self._call_tokens.add(count, {"region": region.value, "call": call, "kind": kind})

    def report_agenda_summary(self, run_id: Tsid, summary: AgendaSummaryDto) -> None:
        """안건 요약에서 대체 결과로 채워진 단위를 단계와 사유로, 버린 모델 출력 항목을 단계로 셉니다.

        단계마다 단위 수(`agenda_unit`)도 세어 대체 비율을 `agenda_fallback` ÷ `agenda_unit` 로 읽습니다.
        대조 단계의 단위는 조각 결론을 대조한 안건이고, 대조가 결론에서 뺀 앞 결론 수는
        `agenda_changed_conclusion` 입니다.

        대체돼도 SUMMARY 영역은 성공이라 영역 지표에는 안 보입니다. 결론이 갈린 안건 수는 로그에만 둡니다.
        """
        stages = (
            ("segmentation", (summary.segmentation,)),
            ("reading", summary.readings),
            ("synthesis", (summary.synthesis,)),
            ("reconciliation", summary.reconciliations),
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
            ("synthesis", 1),
            ("reconciliation", len(summary.reconciliations)),
        ):
            self._agenda_units.add(units, {"stage": stage})
        for stage, failure in fallbacks:
            self._agenda_fallbacks.add(1, {"stage": stage, "code": failure.value})
        drops = {
            "reading": summary.dropped.reading,
            "synthesis": summary.dropped.synthesis,
            "reconciliation": summary.dropped.reconciliation,
        }
        for stage, count in drops.items():
            if count:
                self._agenda_dropped.add(count, {"stage": stage})
        if summary.changed_conclusions:
            self._agenda_changed.add(summary.changed_conclusions)
        if fallbacks or summary.split_conclusions or any(drops.values()):
            logger.info(
                "회의 안건 요약 대체: run_id=%s fallbacks=%s readings=%d split_conclusions=%d "
                "reconciled=%d changed_conclusions=%d dropped=%s",
                run_id,
                ",".join(f"{stage}:{failure.value}" for stage, failure in fallbacks) or "none",
                len(summary.readings),
                summary.split_conclusions,
                len(summary.reconciliations),
                summary.changed_conclusions,
                ",".join(f"{stage}:{count}" for stage, count in drops.items() if count) or "none",
            )
