from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.metrics.names import MODEL, NONE, SEQUENCE_LIMIT
from heymoa.infrastructure.observability.metrics.units import ms

if TYPE_CHECKING:
    from heymoa.infrastructure.observability.metrics import TurnMetrics

__all__ = ["emit"]

logger = logging.getLogger("heymoa.infrastructure.observability.metrics")
"""턴 지표 로그의 로거입니다. 로거 이름은 운영 로그 검색에 쓰여 고정합니다."""


def emit(metrics: TurnMetrics) -> None:
    """턴 지표를 로그 한 줄로 냅니다. 예외는 삼킵니다."""
    try:
        _emit(metrics)
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "실행 지표를 남기지 못했습니다: error_type=%s %s",
            type(exc).__name__,
            failure_where(exc),
        )


def _emit(metrics: TurnMetrics) -> None:
    metrics.closed_awaiting = metrics.approval_since is not None
    metrics.approval_resolved()
    total = time.perf_counter() - metrics.started
    logger.info(
        "실행 지표: feature=%s run_key=%s first_token_ms=%s first_answer_ms=%s total_ms=%d"
        " entry_ms=%d %s %s"
        " approval_wait_ms=%d residual_ms=%d prefill_tokens=%d cache_read_tokens=%d"
        " cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d dropped_unknown=%d"
        " dropped_duplicated=%d dropped_overflowed=%d dropped_unsupported=%d saturated_sections=%d"
        " items=%d evidence=%d"
        " unreadable_usage_calls=%d provider_request_ids=%s"
        " events=%d tools=%d tool_batches=%d"
        " tool_seq=%s tool_repeats=%d refusals=%d tool_failures=%d claims=%d uncited_claims=%d unknown_marks=%d"
        " narration_leaked=%d reference_numbers_shown=%d internal_terms_shown=%d"
        " repairs=%d repairs_passed=%d repair_prefill_tokens=%d repair_output_tokens=%d"
        " delegations=%d explorer_calls=%d explorer_prefill_tokens=%d explorer_output_tokens=%d"
        " dropped_findings=%d writes=%s web_searches=%d web_blocked=%d web_cost=%.6f outcome=%s",
        metrics.feature,
        metrics.run_key,
        NONE if metrics.first_output is None else ms(metrics.first_output - metrics.started),
        NONE if metrics.first_answer is None else ms(metrics.first_answer - metrics.started),
        ms(total),
        ms(metrics.entry or 0.0),
        _stage_fields(metrics),
        _ttft_fields(metrics),
        ms(metrics.approval_wait),
        ms(total - (metrics.entry or 0.0) - sum(metrics.stages.values()) - metrics.approval_wait),
        metrics.prefill_tokens,
        metrics.cache_read_tokens,
        metrics.cache_write_tokens,
        metrics.reasoning_tokens,
        metrics.output_tokens,
        metrics.dropped_unknown,
        metrics.dropped_duplicated,
        metrics.dropped_overflowed,
        metrics.dropped_unsupported,
        metrics.saturated_sections,
        metrics.items,
        metrics.evidence,
        metrics.unreadable_usage_calls,
        _request_ids(metrics),
        metrics.events,
        metrics.tools,
        metrics.tool_batches,
        _sequence(metrics),
        _repeats(metrics),
        metrics.refusals,
        metrics.tool_failures,
        metrics.claims,
        metrics.uncited_claims,
        metrics.unknown_marks,
        metrics.narration_leaked,
        metrics.reference_numbers_shown,
        metrics.internal_terms_shown,
        metrics.repairs,
        metrics.repairs_passed,
        metrics.repair_prefill_tokens,
        metrics.repair_output_tokens,
        metrics.delegations,
        metrics.explorer_calls,
        metrics.explorer_prefill_tokens,
        metrics.explorer_output_tokens,
        metrics.dropped_findings,
        ",".join(metrics.writes) or NONE,
        metrics.web_searches,
        metrics.web_blocked,
        metrics.web_cost,
        metrics.outcome,
    )


def _request_ids(metrics: TurnMetrics) -> str:
    """요청 id 를 `gen-1,gen-2` 처럼 접지 않고 모두 냅니다."""
    return ",".join(metrics.provider_request_ids) or NONE


def _sequence(metrics: TurnMetrics) -> str:
    """도구 순서를 `transcripts.search>notes.read` 처럼 냅니다. 길어지면 뒤를 `+N` 으로 접습니다."""
    head = metrics.tool_names[:SEQUENCE_LIMIT]
    rest = len(metrics.tool_names) - len(head)
    return ">".join([*head, *([f"+{rest}"] if rest else [])])


def _repeats(metrics: TurnMetrics) -> int:
    """같은 도구를 같은 인자로 다시 부른 횟수를 셉니다. 첫 호출은 세지 않습니다."""
    return len(metrics.tool_marks) - len(set(metrics.tool_marks))


def _stage_fields(metrics: TurnMetrics) -> str:
    """단계별 시간을 `context_fetch_ms=120 assemble_ms=3` 처럼 냅니다."""
    return " ".join(f"{name}_ms={ms(seconds)}" for name, seconds in sorted(metrics.stages.items()))


def _ttft_fields(metrics: TurnMetrics) -> str:
    """첫 산출물까지의 시간을 층별로 냅니다. 산출물이 없으면 내지 않습니다."""
    if metrics.first_output is None:
        return ""
    others = sorted((name, ms(sec)) for name, sec in metrics.ttft_stages.items() if name != MODEL)
    left = (
        ms(metrics.first_output - metrics.started)
        - ms(metrics.entry or 0.0)
        - sum(ms for _, ms in others)
    )
    fields = [f"ttft_{name}_ms={ms}" for name, ms in others]
    fields.append(f"ttft_{MODEL}_ms={left}")
    return " ".join(fields)
