from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.metrics.names import MODEL, NONE, REPAIR, SEQUENCE_LIMIT
from heymoa.infrastructure.observability.metrics.units import ms

if TYPE_CHECKING:
    from heymoa.infrastructure.observability.metrics import TurnMetrics

__all__ = ["emit"]

logger = logging.getLogger("heymoa.infrastructure.observability.metrics")
"""파일을 쪼갰다고 운영 로그 이름이 바뀌면 안 됩니다. 로그 이름은 바깥 표면입니다."""


def emit(metrics: TurnMetrics) -> None:
    """한 줄을 냅니다. **예외를 올리지 않습니다** — 부르는 자리가 `finally`입니다."""
    try:
        _emit(metrics)
    except Exception as exc:  # noqa: BLE001 — 계측이 본 기능을 끊으면 안 됩니다.
        logger.debug(
            "실행 지표를 남기지 못했습니다: error_type=%s %s",
            type(exc).__name__,
            failure_where(exc),
        )


def _emit(metrics: TurnMetrics) -> None:
    # 승인을 물어 놓고 닫히는 조각입니다. **여기까지가 이 조각의 대기이고**, 사람이
    # 실제로 기다린 시간은 다음 조각이 이어 받습니다 (`LangGraphAgentRunner`).
    metrics.closed_awaiting = metrics.approval_since is not None
    metrics.approval_resolved()
    total = time.perf_counter() - metrics.started
    logger.info(
        "실행 지표: feature=%s run_key=%s first_token_ms=%s first_answer_ms=%s total_ms=%d"
        " entry_ms=%d %s %s"
        " approval_wait_ms=%d residual_ms=%d prefill_tokens=%d cache_read_tokens=%d"
        " cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d dropped_unknown=%d"
        " dropped_duplicated=%d dropped_overflowed=%d dropped_unsupported=%d saturated_sections=%d"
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
    _score(metrics, total)


def _request_ids(metrics: TurnMetrics) -> str:
    """`gen-1,gen-2`처럼 냅니다. **도구 이름과 달리 접지 않습니다** — 접으면 조인 키가 아닙니다."""
    return ",".join(metrics.provider_request_ids) or NONE


def _sequence(metrics: TurnMetrics) -> str:
    """`transcripts.search>notes.read`처럼 냅니다. 길어지면 뒤를 `+N`으로 접습니다."""
    head = metrics.tool_names[:SEQUENCE_LIMIT]
    rest = len(metrics.tool_names) - len(head)
    return ">".join([*head, *([f"+{rest}"] if rest else [])])


def _repeats(metrics: TurnMetrics) -> int:
    """같은 도구를 같은 인자로 다시 부른 횟수입니다. 첫 호출은 안 셉니다."""
    return len(metrics.tool_marks) - len(set(metrics.tool_marks))


def _stage_fields(metrics: TurnMetrics) -> str:
    """`context_fetch_ms=120 assemble_ms=3 model_ms=1840`처럼 냅니다."""
    return " ".join(f"{name}_ms={ms(seconds)}" for name, seconds in sorted(metrics.stages.items()))


def _ttft_fields(metrics: TurnMetrics) -> str:
    """첫 산출물까지의 층입니다. `entry_ms`와 더하면 `first_token_ms`가 됩니다.

    산출물이 없으면 아무것도 안 냅니다. 0으로 내면 "즉시"로 읽힙니다.

    `ttft_model_ms`는 남은 몫입니다. 모델이 첫 토큰을 내기까지에 더해 노드 사이
    오버헤드가 여기 섞입니다. 그래서 이 값만으로 모델을 탓하지 않습니다.
    """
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


def _score(metrics: TurnMetrics, total: float) -> None:
    """분포로 봐야 하는 값은 trace에도 남깁니다. 실패하면 조용히 넘어갑니다.

    실행이 이미 끝난 뒤라 "지금 이 trace"로 붙는 방법은 안 씁니다. 잡아둔 id로
    직접 붙입니다.
    """
    if metrics.trace_id is None:
        return
    try:
        from langfuse import get_client

        client = get_client()
        for name, value in _scores(metrics, total):
            client.create_score(name=name, value=value, trace_id=metrics.trace_id)
    except Exception as exc:  # noqa: BLE001 — 계측이 본 기능을 끊으면 안 됩니다.
        logger.debug(
            "실행 지표를 trace에 못 남겼습니다: error_type=%s %s",
            type(exc).__name__,
            failure_where(exc),
        )


def _scores(metrics: TurnMetrics, total: float) -> list[tuple[str, float]]:
    """점수로 남길 것들입니다. 캐시 비율은 추세로 봐야 해서 로그로는 안 보입니다.

    적중과 쓰기를 같이 남깁니다. 되돌리는 기준이 두 비율에 걸려 있습니다
    (`docs/decisions/2026-08-03-responses-api-without-server-state.md`).
    """
    scores = [
        ("total_seconds", total),
        # 사람을 기다린 시간을 뺀 몫입니다. `total_seconds`는 안 건드립니다.
        # 그것을 고치면 이미 쌓인 분포와 비교가 끊깁니다.
        ("busy_seconds", total - metrics.approval_wait),
        # 호출 수입니다. 이름과 달리 왕복이 아니지만 정의를 안 바꿉니다 —
        # 바꾸면 이미 쌓인 분포와 비교가 끊깁니다. 왕복은 아래 값이 갖습니다.
        ("tool_roundtrips", float(metrics.tools)),
        ("tool_batches", float(metrics.tool_batches)),
    ]
    if metrics.first_output is not None:
        scores.append(("ttft_seconds", metrics.first_output - metrics.started))
    if metrics.output_tokens:
        scores.append(("output_tokens", float(metrics.output_tokens)))
    if metrics.prefill_tokens:
        scores.append(("cache_hit_ratio", metrics.cache_read_tokens / metrics.prefill_tokens))
        scores.append(("cache_write_ratio", metrics.cache_write_tokens / metrics.prefill_tokens))
    if metrics.claims:
        scores.append(("uncited_ratio", metrics.uncited_claims / metrics.claims))
    if metrics.repairs:
        # 꺼 둔 배포의 턴이 0 으로 분포를 누르지 않게 고쳐 쓴 턴에만 남깁니다.
        scores.append(("repairs", float(metrics.repairs)))
        scores.append(("repairs_passed", float(metrics.repairs_passed)))
        scores.append(("repair_seconds", metrics.stages.get(REPAIR, 0.0)))
    if metrics.delegations:
        # 맡기지 않은 턴이 0 으로 분포를 누르지 않게 맡긴 턴에만 남깁니다.
        scores.append(("delegations", float(metrics.delegations)))
        scores.append(("explorer_calls", float(metrics.explorer_calls)))
    if metrics.web_searches:
        # 웹을 열지 않은 턴의 0 이 분포를 끌어내리지 않게, 웹을 연 턴에만 남깁니다.
        scores.append(("web_searches", float(metrics.web_searches)))
        scores.append(("web_cost", metrics.web_cost))
    if metrics.items:
        scores.append(("evidence_per_item", metrics.evidence / metrics.items))
    if metrics.saturated_sections:
        scores.append(("saturated_sections", float(metrics.saturated_sections)))
    dropped = (
        metrics.dropped_unknown
        + metrics.dropped_duplicated
        + metrics.dropped_overflowed
        + metrics.dropped_unsupported
    )
    if dropped:
        # 0을 늘 남기면 분포가 "드롭 없음"으로 눌립니다. 사유는 로그가 갖습니다.
        scores.append(("evidence_dropped", float(dropped)))
    return scores
