"""그래프 노드의 실행 구간을 한 실행 동안 모아 단계별 벽시계 시간으로 줄입니다.

같은 이름의 노드가 여럿 돌면(Send 팬아웃) 첫 시작부터 마지막 끝까지를 그 단계의 시간으로 봅니다.
구간은 state 가 아니라 실행마다 따로 여는 수집기에 모아, 그래프가 실패하거나 취소돼도 끝난 단계를 남깁니다.
"""

import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["Span", "StepReport", "stage_seconds", "timed", "timing_steps"]

type Span = tuple[str, float, float]
"""노드 이름, 시작, 끝(단조 시계 초)입니다."""

type StepReport = Callable[[Tsid, Mapping[str, float]], None]
"""회의 하나의 단계별 시간을 관측에 넘깁니다."""

_SPANS: ContextVar[list[Span] | None] = ContextVar("graph_step_spans", default=None)


def timed[S](name: str, node: Callable[[S], Awaitable[Mapping[str, object]]]) -> Any:
    """노드가 끝나면(실패해도) 지금 열린 수집기에 구간 하나를 더합니다."""

    async def run(state: S) -> Mapping[str, object]:
        started = time.monotonic()
        try:
            return await node(state)
        finally:
            spans = _SPANS.get()
            if spans is not None:
                spans.append((name, started, time.monotonic()))

    return run


@asynccontextmanager
async def timing_steps(report: StepReport, run_id: Tsid) -> AsyncIterator[None]:
    """블록 안에서 돈 노드의 단계 시간을 블록이 끝날 때 한 번 넘깁니다. 예외는 그대로 올립니다."""
    spans: list[Span] = []
    token = _SPANS.set(spans)
    try:
        yield
    finally:
        _SPANS.reset(token)
        report(run_id, stage_seconds(spans))


def stage_seconds(spans: list[Span]) -> dict[str, float]:
    """단계 이름마다 첫 시작부터 마지막 끝까지의 초입니다. 처음 끝난 순서를 지킵니다."""
    bounds: dict[str, tuple[float, float]] = {}
    for name, started, ended in spans:
        first, last = bounds.get(name, (started, ended))
        bounds[name] = (min(first, started), max(last, ended))
    return {name: last - first for name, (first, last) in bounds.items()}
