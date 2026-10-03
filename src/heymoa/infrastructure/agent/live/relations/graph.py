"""실시간 관계 흐름 그래프. 도착 모으기 → 도착마다 판정(Send) → 이력 반영.

    START → collect ─┬─ Send × 도착 → ask ─┐
                     └─────────────────────┴→ settle → END

노드는 `RelationStage` 와 `build_relation_cycle` 만 부릅니다. 판정의 동시 실행 상한은 run config 의
`max_concurrency` 가 겁니다. 도착 하나의 실패·시간 초과는 `RelationStage.ask_arrival` 가 그 도착의 관계 없음으로
바꿔 나머지 도착을 막지 않습니다. 왜 노드 안에서 잡는지는
[ADR](../../../../../../docs/decisions/2026-10-01-dag-flows-use-langgraph.md)에 있습니다.
"""

import asyncio
import operator
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.relations import RelationCountsDto
from heymoa.application.interfaces.relations import RelationFlow
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.application.services.relations.stage import (
    JudgedArrival,
    RelationRound,
    RelationStage,
)
from heymoa.infrastructure.observability import Callbacks

__all__ = ["LangGraphRelationFlow"]


# 그래프 상태 두 타입은 이 그래프만 쓰는 모양이라 구현과 함께 둡니다.
class _State(TypedDict, total=False):
    snapshot: LiveSnapshotDto
    changes: tuple[ChangeDto, ...]
    round: RelationRound | None
    judged: Annotated[list[tuple[int, JudgedArrival]], operator.add]
    counts: RelationCountsDto | None


class _AskTask(TypedDict):
    round: RelationRound
    index: int


class LangGraphRelationFlow(RelationFlow):
    """`callbacks` 는 흐름 한 번의 trace 를 엽니다. 노드 안의 판정 호출은 그 아래로 이어집니다."""

    def __init__(
        self,
        stage: RelationStage,
        *,
        judge_seconds: float,
        ledger_seconds: float,
        max_concurrency: int,
        callbacks: Callbacks = list,
    ) -> None:
        """Args:
        judge_seconds: 판정 호출 하나의 상한입니다(`relation_timeout_seconds`).
        ledger_seconds: 판정 밖(도착 모으기·이력 쓰기) 한 단계의 상한입니다(`relation_ledger_seconds`).
        """
        self._graph = _build_graph(stage, judge_seconds, ledger_seconds)
        self._max_concurrency = max_concurrency
        self._callbacks = callbacks

    async def run_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> RelationCountsDto | None:
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "live-relations",
            "metadata": {"note_id": str(snapshot.note_id)},
            "max_concurrency": self._max_concurrency,
        }
        state = await self._graph.ainvoke({"snapshot": snapshot, "changes": tuple(changes)}, config)
        counts: RelationCountsDto | None = state["counts"]
        return counts


def _build_graph(stage: RelationStage, judge_seconds: float, ledger_seconds: float) -> Any:
    graph = StateGraph(_State)
    graph.add_node("collect", _collect_node(stage, ledger_seconds))
    graph.add_node("ask", _ask_node(stage, judge_seconds), input_schema=_AskTask)
    graph.add_node("settle", _settle_node(stage, ledger_seconds))
    graph.add_edge(START, "collect")
    graph.add_conditional_edges("collect", _fan_out, ["ask", "settle"])
    graph.add_edge("ask", "settle")
    graph.add_edge("settle", END)
    return graph.compile()


def _collect_node(stage: RelationStage, seconds: float) -> Any:
    """판정 안 받은 명제를 도착으로 고르고 이력을 읽어 끝점 변화에 반응합니다."""

    async def node(state: _State) -> _State:
        snapshot = state["snapshot"]
        async with asyncio.timeout(seconds):
            judged = await stage.load_judged_propositions(snapshot.note_id)
            cycle = await build_relation_cycle(snapshot, judged, state["changes"], stage)
            round_ = None if cycle is None else await stage.begin_round(cycle)
        return {"round": round_}

    return node


def _fan_out(state: _State) -> list[Send] | str:
    """도착마다 판정을 하나씩 보냅니다. 도착이 없으면 바로 반영으로 갑니다."""
    round_ = state["round"]
    if round_ is None:
        return "settle"
    sends = [
        Send("ask", _AskTask(round=round_, index=index))
        for index in range(len(round_.cycle.arrivals))
    ]
    return sends or "settle"


def _ask_node(stage: RelationStage, seconds: float) -> Any:
    async def node(task: _AskTask) -> _State:
        round_, index = task["round"], task["index"]
        judged = await stage.ask_arrival(round_, round_.cycle.arrivals[index], seconds=seconds)
        return {"judged": [(index, judged)]}

    return node


def _settle_node(stage: RelationStage, seconds: float) -> Any:
    """판정을 끝난 순서가 아니라 도착 순서로 이력에 옮깁니다."""

    async def node(state: _State) -> _State:
        round_ = state["round"]
        if round_ is None:
            return {"counts": None}
        judged = [item for _, item in sorted(state.get("judged", []), key=_index)]
        async with asyncio.timeout(seconds):
            outcome = await stage.finish_round(round_, judged)
        return {"counts": outcome.counts}

    return node


def _index(item: tuple[int, JudgedArrival]) -> int:
    return item[0]
