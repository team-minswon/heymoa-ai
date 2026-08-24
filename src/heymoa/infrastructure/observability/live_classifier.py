import logging
from collections.abc import Mapping
from typing import Any

from opentelemetry import metrics
from opentelemetry.metrics import Meter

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

    def completed(
        self,
        *,
        run_key: str,
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
    ) -> None:
        self._emit(
            run_key=run_key,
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
        model_version: str,
        model_ms: int | None,
        error: BaseException,
    ) -> None:
        self._emit(
            run_key=run_key,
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
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
        outcome: str,
        error_type: str | None,
    ) -> None:
        try:
            tokens = _tokens(usage)
            logger.info(
                "실시간 classifier 호출: run_key=%s model_version=%s provider_request_id=%s "
                "model_ms=%s model_calls=1 input_tokens=%d cache_read_tokens=%d "
                "cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d "
                "outcome=%s error_type=%s",
                run_key,
                model_version,
                provider_request_id or "none",
                "none" if model_ms is None else model_ms,
                tokens["input"],
                tokens["cache_read"],
                tokens["cache_write"],
                tokens["reasoning"],
                tokens["output"],
                outcome,
                error_type or "none",
            )
            self._calls.add(1, {"outcome": outcome})
            if model_ms is not None:
                self._duration.record(model_ms, {"outcome": outcome})
            for token_type, value in tokens.items():
                self._tokens.add(value, {"token_type": token_type})
        except Exception as observer_error:  # noqa: BLE001
            logger.debug(
                "실시간 classifier 지표를 남기지 못했습니다: error_type=%s",
                type(observer_error).__name__,
            )


def _tokens(usage: Mapping[str, Any] | None) -> dict[str, int]:
    usage = usage or {}
    input_details = usage.get("input_token_details")
    output_details = usage.get("output_token_details")
    return {
        "input": _count(usage.get("input_tokens")),
        "cache_read": _detail(input_details, "cache_read"),
        "cache_write": _detail(input_details, "cache_creation"),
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
