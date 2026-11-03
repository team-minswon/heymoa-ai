from collections.abc import Mapping
from typing import Any

from heymoa.infrastructure.observability.live_classifier import LiveClassifierObserver

__all__ = ["PublicSmokeClassifierObserver"]

_RUN_PREFIX = "smoke_"


class PublicSmokeClassifierObserver(LiveClassifierObserver):
    def __init__(self) -> None:
        self._reports: dict[str, dict[str, dict[str, Any]]] = {}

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
        finish_reason: str | None = None,
    ) -> None:
        self._reports.setdefault(_case_id(run_key), {})[call] = _report(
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
        finish_reason: str | None = None,
        provider: str | None = None,
    ) -> None:
        self._reports.setdefault(_case_id(run_key), {})[call] = _report(
            model_version=model_version,
            model_ms=model_ms,
            usage=None,
            provider_request_id=None,
            provider_service_tier=None,
            outcome="error",
            error_type=type(error).__name__,
        )

    def report(self) -> dict[str, dict[str, dict[str, Any]]]:
        """호출별로 나눠 냅니다. 합치면 "호출당 입력"이 두 호출의 혼합이라 어느 쪽도 못 읽습니다."""
        return {
            case_id: {call: dict(report) for call, report in sorted(calls.items())}
            for case_id, calls in sorted(self._reports.items())
        }


def _report(
    *,
    model_version: str,
    model_ms: int | None,
    usage: Mapping[str, Any] | None,
    provider_request_id: str | None,
    provider_service_tier: str | None,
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
        "providerServiceTier": provider_service_tier,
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
