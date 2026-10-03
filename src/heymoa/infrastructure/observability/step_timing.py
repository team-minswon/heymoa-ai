"""그래프 노드의 실행 구간을 state 에 모아 단계별 벽시계 시간으로 줄입니다.

같은 이름의 노드가 여럿 돌면(Send 팬아웃) 첫 시작부터 마지막 끝까지를 그 단계의 시간으로 봅니다.
"""

import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["Span", "StepReport", "stage_seconds", "timed"]

type Span = tuple[str, float, float]
"""노드 이름, 시작, 끝(단조 시계 초)입니다."""

type StepReport = Callable[[Tsid, Mapping[str, float]], None]
"""회의 하나의 단계별 시간을 관측에 넘깁니다."""


def timed[S](name: str, node: Callable[[S], Awaitable[Mapping[str, object]]]) -> Any:
    """노드의 반환에 `spans` 한 칸을 더합니다. state 의 `spans` 는 이어붙이는 reducer 여야 합니다."""

    async def run(state: S) -> dict[str, object]:
        started = time.monotonic()
        update = await node(state)
        return {**update, "spans": [(name, started, time.monotonic())]}

    return run


def stage_seconds(spans: list[Span]) -> dict[str, float]:
    """단계 이름마다 첫 시작부터 마지막 끝까지의 초입니다. 처음 나온 순서를 지킵니다."""
    bounds: dict[str, tuple[float, float]] = {}
    for name, started, ended in spans:
        first, last = bounds.get(name, (started, ended))
        bounds[name] = (min(first, started), max(last, ended))
    return {name: last - first for name, (first, last) in bounds.items()}
