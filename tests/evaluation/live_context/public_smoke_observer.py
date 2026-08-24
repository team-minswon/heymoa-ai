from collections.abc import Mapping
from typing import Any

from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver

__all__ = ["PublicSmokeClassifierObserver"]

_RUN_PREFIX = "smoke_"


class PublicSmokeClassifierObserver(LiveClassifierObserver):
    def __init__(self) -> None:
        self._reports: dict[str, dict[str, Any]] = {}

    def completed(
        self,
        *,
        run_key: str,
        model_version: str,
        model_ms: int | None,
        usage: Mapping[str, Any] | None,
        provider_request_id: str | None,
    ) -> None:
        self._reports[_case_id(run_key)] = _report(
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
        self._reports[_case_id(run_key)] = _report(
            model_version=model_version,
            model_ms=model_ms,
            usage=None,
            provider_request_id=None,
            outcome="error",
            error_type=type(error).__name__,
        )

    def report(self) -> dict[str, dict[str, Any]]:
        return {case_id: dict(self._reports[case_id]) for case_id in sorted(self._reports)}


def _report(
    *,
    model_version: str,
    model_ms: int | None,
    usage: Mapping[str, Any] | None,
    provider_request_id: str | None,
    outcome: str,
    error_type: str | None,
) -> dict[str, Any]:
    usage = usage or {}
    input_details = usage.get("input_token_details")
    output_details = usage.get("output_token_details")
    return {
        "modelVersion": model_version,
        "modelMs": model_ms,
        "inputTokens": _count(usage.get("input_tokens")),
        "cacheReadTokens": _detail(input_details, "cache_read"),
        "cacheWriteTokens": _detail(input_details, "cache_creation"),
        "reasoningTokens": _detail(output_details, "reasoning"),
        "outputTokens": _count(usage.get("output_tokens")),
        "providerRequestId": provider_request_id,
        "outcome": outcome,
        "errorType": error_type,
    }


def _case_id(run_key: str) -> str:
    return run_key.removeprefix(_RUN_PREFIX)


def _detail(value: Any, key: str) -> int:
    return _count(value.get(key)) if isinstance(value, Mapping) else 0


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
