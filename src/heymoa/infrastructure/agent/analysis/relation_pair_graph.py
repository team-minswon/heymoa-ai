"""같은 회의의 명제 쌍을 Send 로 병렬 판정합니다."""

import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import MeetingLinkDto
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationCallResultDto,
    RelationPairsDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingLinkJudge
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.proposal_pairs import (
    within_pair_batches,
)
from heymoa.application.services.meeting_analysis.relations.relation_links import (
    latest_same_meeting_links,
    pair_links_from,
)

__all__ = ["RelationPairGraph"]

type _Quietly = Callable[[Callable[[], Awaitable[Any]], str], Awaitable[Any]]


class _State(TypedDict, total=False):
    run_id: Tsid
    batches: tuple[RelationPairsDto, ...]
    links: Annotated[list[MeetingLinkDto], operator.add]
    completed: Annotated[int, operator.add]
    failed: Annotated[int, operator.add]


class _Task(TypedDict):
    run_id: Tsid
    batch: RelationPairsDto


class RelationPairGraph:
    def __init__(
        self,
        judge: MeetingLinkJudge,
        policy: MeetingLinksPolicy,
        max_concurrency: int,
        quietly: _Quietly,
    ) -> None:
        self._policy = policy
        self._max_concurrency = max_concurrency
        graph = StateGraph(_State)
        graph.add_node("judge", _judge_node(judge, quietly), input_schema=_Task)
        graph.add_conditional_edges(START, _fan_out, ["judge", END])
        graph.add_edge("judge", END)
        self._graph = graph.compile()

    async def ainvoke(self, inputs: MeetingInputDto, run_id: Tsid) -> RelationCallResultDto:
        batches = within_pair_batches(inputs, self._policy)
        if not batches:
            return RelationCallResultDto()
        state = await self._graph.ainvoke(
            {"run_id": run_id, "batches": batches},
            {
                "run_name": "within-meeting-relations",
                "metadata": {"run_key": str(run_id), "region": AnalysisRegion.RELATIONS.value},
                "max_concurrency": self._max_concurrency,
            },
        )
        return RelationCallResultDto(
            latest_same_meeting_links(inputs, state.get("links", [])),
            state.get("completed", 0),
            state.get("failed", 0),
            state.get("completed", 0),
        )


def _fan_out(state: _State) -> list[Send] | str:
    return [
        Send("judge", _Task(run_id=state["run_id"], batch=batch)) for batch in state["batches"]
    ] or END


def _judge_node(judge: MeetingLinkJudge, quietly: _Quietly) -> Any:
    async def node(task: _Task) -> _State:
        batch = task["batch"]
        answers = await quietly(lambda: judge.judge_pairs(batch, task["run_id"]), "relation_pairs")
        return {
            "links": list(pair_links_from(batch, answers or ())),
            "completed": int(answers is not None),
            "failed": int(answers is None),
        }

    return node
