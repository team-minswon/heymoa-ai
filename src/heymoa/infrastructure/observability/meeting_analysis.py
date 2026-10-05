import logging
from collections.abc import Mapping
from typing import get_args

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto, UnitFailure
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelationsDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.evaluation import EvaluationReport
from heymoa.application.services.meeting_analysis.meeting_execution_service import ReleaseOutcome
from heymoa.infrastructure.observability.metrics import TurnMetrics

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
        self._call_tokens = meter.create_counter("heymoa.meeting_analysis.call.tokens")
        self._agenda_units = meter.create_counter("heymoa.meeting_analysis.agenda_unit")
        self._agenda_changed = meter.create_counter(
            "heymoa.meeting_analysis.agenda_changed_conclusion"
        )
        self._evaluation_observations = meter.create_counter(
            "heymoa.meeting_analysis.evaluation.observation"
        )
        self._evaluation_dropped = meter.create_counter(
            "heymoa.meeting_analysis.evaluation.dropped"
        )
        self._evaluation_unavailable = meter.create_counter(
            "heymoa.meeting_analysis.evaluation.unavailable"
        )
        self._refinement = meter.create_counter("heymoa.meeting_analysis.relation_refinement")
        self._refinement_cluster = meter.create_histogram(
            "heymoa.meeting_analysis.relation_refinement.cluster_size"
        )
        self._releases = meter.create_counter("heymoa.meeting_analysis.release")
        # 드문 사건이라 계열을 0 으로 먼저 둡니다. 첫 사건 때 생기면 increase() 가 그 표본을 놓칩니다.
        for outcome in get_args(ReleaseOutcome.__value__):
            self._releases.add(0, {"outcome": outcome})

    def report_release(self, outcome: ReleaseOutcome) -> None:
        """종료 정리가 어떻게 끝났는지 셉니다. `conflict` 는 인수된 뒤라 남의 실행을 둔 것입니다."""
        self._releases.add(1, {"outcome": outcome})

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

        같은 회의 입력을 나누는 관계·평가가 서로의 앞부분을 읽는지가 여기서만 갈립니다.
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
            "segmentation": summary.dropped.segmentation,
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

    def report_relation_refinement(self, run_id: Tsid, refined: RefinedRelationsDto) -> None:
        """관계 다듬기 한 판의 수를 종류(`outcome`)별로 더하고 덩어리 크기를 남깁니다."""
        report = refined.report
        for outcome, count in (
            ("relation", len(refined.relations)),
            ("inherited", report.inherited),
            ("cut", report.cut),
            ("changed", report.changed),
            ("filled", report.filled),
            ("call", report.calls),
            ("call_failed", len(report.failures)),
            ("dropped", report.dropped),
            ("ledger_failed", int(report.ledger_failed)),
        ):
            self._refinement.add(count, {"outcome": outcome})
        for size in report.cluster_sizes:
            self._refinement_cluster.record(size)

    def report_steps(self, graph: str, run_id: Tsid, seconds: Mapping[str, float]) -> None:
        """그래프 한 판의 단계별 시간을 한 줄로 남깁니다. 영역 안에서 어디가 오래 걸렸는지 봅니다."""
        steps = " ".join(f"{name}={value:.2f}" for name, value in seconds.items())
        logger.info("회의 단계 시간: run_id=%s graph=%s %s", run_id, graph, steps)

    def report_evaluation(self, run_id: Tsid, report: EvaluationReport) -> None:
        """평가 한 판을 로그 한 줄과 축별 지표로 남깁니다. 버린 관찰은 축과 사유 코드만 싣습니다.

        사유 문장은 모델이 지은 라벨을 담을 수 있어 싣지 않습니다. 루브릭을 끈 판은 `rubric=none` 입니다.
        """
        rubric = report.rubric or "none"
        for axis, count in report.observations:
            self._evaluation_observations.add(count, {"axis": axis.value, "rubric": rubric})
        dropped = [
            ("unknown" if item.axis is None else item.axis.value, item.code.value)
            for item in report.dropped
        ]
        for axis_name, reason in dropped:
            self._evaluation_dropped.add(1, {"axis": axis_name, "reason": reason})
        if report.unavailable:
            self._evaluation_unavailable.add(1, {"rubric": rubric})
        logger.log(
            logging.WARNING if report.dropped else logging.INFO,
            "회의 평가: run_id=%s rubric=%s prompt=%s observations=%s dropped=%s unavailable=%s",
            run_id,
            rubric,
            report.prompt,
            ",".join(f"{axis.value}:{count}" for axis, count in report.observations),
            ",".join(f"{axis_name}:{reason}" for axis_name, reason in dropped) or "none",
            report.unavailable,
        )
