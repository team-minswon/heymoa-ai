import logging
from collections import Counter
from collections.abc import Mapping
from typing import Any

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.live import ClassificationResultDto
from heymoa.application.services.live.precision import PrecisionOutcome
from heymoa.domain.value_objects.change import DropReason
from heymoa.infrastructure.llm.usage import GatewayUsage, normalize

logger = logging.getLogger(__name__)


class LiveClassifierObserver:
    def __init__(
        self,
        meter: Meter | None = None,
    ) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.live_context.model.call")
        self._tokens = selected.create_counter("heymoa.live_context.model.token")
        self._duration = selected.create_histogram("heymoa.live_context.model.duration", unit="ms")
        self._cycles = selected.create_counter("heymoa.live_context.cycle")
        self._deltas = selected.create_counter("heymoa.live_context.delta")
        self._drops = selected.create_counter("heymoa.live_context.drop")
        self._verdicts = selected.create_counter("heymoa.live_context.precision.verdict")
        self._judge_failures = selected.create_counter("heymoa.live_context.precision.failure")
        self._judge_skips = selected.create_counter("heymoa.live_context.precision.skipped")

    def judged(self, *, run_key: str, outcome: PrecisionOutcome) -> None:
        """정밀 판정이 유지·변경·버린 수와 실패·건너뜀입니다. 그 둘은 추출 결과로 섰습니다."""
        try:
            logger.info(
                "실시간 정밀 판정: run_key=%s kept=%d changed=%d dropped=%d error_type=%s "
                "skipped=%s",
                run_key,
                outcome.kept,
                outcome.changed,
                outcome.dropped,
                outcome.error or "none",
                outcome.skipped or "none",
            )
            if outcome.skipped is not None:
                self._judge_skips.add(1, {"reason": outcome.skipped})
                return
            if outcome.error is not None:
                self._judge_failures.add(1, {"error_type": outcome.error})
                return
            for verdict, count in (
                ("kept", outcome.kept),
                ("changed", outcome.changed),
                ("dropped", outcome.dropped),
            ):
                self._verdicts.add(count, {"verdict": verdict})
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "실시간 정밀 판정 지표를 남기지 못했습니다: error_type=%s", type(error).__name__
            )

    def classified(self, *, run_key: str, result: ClassificationResultDto, elapsed_ms: int) -> None:
        """cycle 하나가 무엇을 냈는지입니다.

        **모델 호출 지표만으로는 이 lane 을 못 읽습니다.** 호출이 성공해도 낸 것이 0 이거나
        전부 버려질 수 있고, 그 둘은 값이 다릅니다. 포화 플래그가 켜진 cycle 은 상한이
        판단을 자른 것이라 따로 셉니다.

        본문은 안 싣습니다 — 개수와 사유 이름뿐입니다.
        """
        try:
            reasons = Counter(drop.reason for drop in result.drops)
            logger.info(
                "실시간 분류 cycle: run_key=%s elapsed_ms=%d deltas=%d drops=%d "
                "raw_delta_count=%d semantic_units=%d shortlist=%d "
                "partial_invalid=%s raw_saturated=%s unit_saturated=%s "
                "trimmed_references=%d drop_reasons=%s",
                run_key,
                elapsed_ms,
                len(result.changes),
                len(result.drops),
                result.raw_delta_count,
                result.semantic_unit_count,
                len(result.model_input.proposals),
                result.partial_invalid,
                result.raw_delta_saturated,
                result.semantic_unit_saturated,
                result.trimmed_references,
                _reasons(reasons) or "none",
            )
            self._cycles.add(
                1,
                {
                    "silent": not result.changes,
                    "partial_invalid": result.partial_invalid,
                    "raw_saturated": result.raw_delta_saturated,
                    "unit_saturated": result.semantic_unit_saturated,
                },
            )
            self._deltas.add(len(result.changes), {"shortlist_version": result.shortlist_version})
            for reason, count in reasons.items():
                self._drops.add(count, {"reason": reason.value})
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "실시간 분류 cycle 지표를 남기지 못했습니다: error_type=%s",
                type(error).__name__,
            )

    def completed(
        self,
        *,
        run_key: str,
        call: str,
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
    ) -> None:
        self._emit(
            run_key=run_key,
            call=call,
            model_version=model_version,
            model_ms=model_ms,
            usage=usage,
            provider_request_id=provider_request_id,
            outcome="ok",
            error_type=None,
        )

    def failed(
        self,
        *,
        run_key: str,
        call: str,
        model_version: str,
        model_ms: int | None,
        error: BaseException,
    ) -> None:
        self._emit(
            run_key=run_key,
            call=call,
            model_version=model_version,
            model_ms=model_ms,
            usage=None,
            provider_request_id=None,
            outcome="error",
            error_type=type(error).__name__,
        )

    def _emit(
        self,
        *,
        run_key: str,
        call: str,
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
        outcome: str,
        error_type: str | None,
    ) -> None:
        try:
            counted = normalize(usage)
            tokens = _tokens(counted)
            logger.info(
                "실시간 classifier 호출: run_key=%s call=%s model_version=%s provider_request_id=%s "
                "model_ms=%s model_calls=1 input_tokens=%d cache_read_tokens=%d "
                "cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d "
                "usage_unreadable=%s outcome=%s error_type=%s",
                run_key,
                call,
                model_version,
                provider_request_id or "none",
                "none" if model_ms is None else model_ms,
                tokens["input"],
                tokens["cache_read"],
                tokens["cache_write"],
                tokens["reasoning"],
                tokens["output"],
                counted.unreadable,
                outcome,
                error_type or "none",
            )
            # `call` 이 속성에 있어야 detect 와 link 의 비용·지연을 갈라 볼 수 있습니다.
            # 둘은 매 cycle 도는 호출과 검출된 cycle 에만 도는 호출이라 합치면 둘 다 못 읽습니다.
            attributes = {
                "call": call,
                "outcome": outcome,
            }
            self._calls.add(1, attributes)
            if model_ms is not None:
                self._duration.record(model_ms, attributes)
            for token_type, value in tokens.items():
                self._tokens.add(value, {"call": call, "token_type": token_type})
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "실시간 classifier 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )


def _reasons(counted: Counter[DropReason]) -> str:
    return " ".join(f"{reason.value.lower()}={n}" for reason, n in sorted(counted.items()))


def _tokens(counted: GatewayUsage) -> dict[str, int]:
    return {
        "input": counted.input_tokens,
        "cache_read": counted.cache_read_tokens,
        "cache_write": counted.cache_write_tokens,
        "reasoning": counted.reasoning_tokens,
        "output": counted.output_tokens,
    }
