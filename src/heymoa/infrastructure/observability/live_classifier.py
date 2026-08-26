import logging
from collections import Counter
from collections.abc import Mapping
from typing import Any

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.live_context import ClassificationResult
from heymoa.domain.value_objects.live_context import DropReason
from heymoa.infrastructure.observability.metrics import cache_tokens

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

    def classified(self, *, run_key: str, result: ClassificationResult, elapsed_ms: int) -> None:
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
                "partial_invalid=%s raw_saturated=%s unit_saturated=%s drop_reasons=%s",
                run_key,
                elapsed_ms,
                len(result.deltas),
                len(result.drops),
                result.raw_delta_count,
                result.semantic_unit_count,
                len(result.shortlist),
                result.partial_invalid,
                result.raw_delta_saturated,
                result.semantic_unit_saturated,
                _reasons(reasons) or "none",
            )
            self._cycles.add(
                1,
                {
                    "silent": not result.deltas,
                    "partial_invalid": result.partial_invalid,
                    "raw_saturated": result.raw_delta_saturated,
                    "unit_saturated": result.semantic_unit_saturated,
                },
            )
            self._deltas.add(len(result.deltas), {"shortlist_version": result.shortlist_version})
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
        provider_service_tier: str | None = None,
    ) -> None:
        self._emit(
            run_key=run_key,
            call=call,
            model_version=model_version,
            model_ms=model_ms,
            usage=usage,
            provider_request_id=provider_request_id,
            provider_service_tier=provider_service_tier,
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
            provider_service_tier=None,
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
        provider_service_tier: str | None,
        outcome: str,
        error_type: str | None,
    ) -> None:
        try:
            tokens = _tokens(usage)
            logger.info(
                "실시간 classifier 호출: run_key=%s call=%s model_version=%s provider_request_id=%s "
                "provider_service_tier=%s "
                "model_ms=%s model_calls=1 input_tokens=%d cache_read_tokens=%d "
                "cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d "
                "outcome=%s error_type=%s",
                run_key,
                call,
                model_version,
                provider_request_id or "none",
                provider_service_tier or "unknown",
                "none" if model_ms is None else model_ms,
                tokens["input"],
                tokens["cache_read"],
                tokens["cache_write"],
                tokens["reasoning"],
                tokens["output"],
                outcome,
                error_type or "none",
            )
            # `call` 이 속성에 있어야 detect 와 link 의 비용·지연을 갈라 볼 수 있습니다.
            # 둘은 매 cycle 도는 호출과 검출된 cycle 에만 도는 호출이라 합치면 둘 다 못 읽습니다.
            attributes = {
                "call": call,
                "outcome": outcome,
                "service_tier": provider_service_tier or "unknown",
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


def _tokens(usage: Mapping[str, Any] | None) -> dict[str, int]:
    usage = usage or {}
    input_details = usage.get("input_token_details")
    output_details = usage.get("output_token_details")
    return {
        "input": _count(usage.get("input_tokens")),
        "cache_read": cache_tokens(input_details, "cache_read"),
        "cache_write": cache_tokens(input_details, "cache_creation"),
        "reasoning": _detail(output_details, "reasoning"),
        "output": _count(usage.get("output_tokens")),
    }


def _detail(value: Any, key: str) -> int:
    return _count(value.get(key)) if isinstance(value, Mapping) else 0


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
