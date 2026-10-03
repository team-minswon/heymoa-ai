"""회의 뒤 분석 그래프. 영역 셋을 의존이 허락하는 만큼 함께 돌리고 서버 순서대로 냅니다.

    요약이 관계 위에 설 때 (안건 해석이 관계를 읽음)
    START ─┬─ relations_lane[relations → summary] ─┬→ gate → END
           └─ evaluation ──────────────────────────┘
    요약이 관계를 읽지 않을 때 (기본)
    START ─┬─ relations ──┬→ gate → END
           ├─ evaluation ─┤
           └─ summary ────┘

평가는 관계를 읽지 않아 관계와 함께 돕니다. 관계 → 요약을 하위 그래프 하나로 묶은 것은 평가가 오래 걸려도
요약이 평가를 기다리지 않게 하려는 것입니다 — 한 단계의 노드는 모두 끝나야 다음 단계로 넘어갑니다.
`gate` 는 관계가 실패하면 요약을 같은 사유로 닫습니다.

노드는 application 의 영역 단계만 부르고, 실패·시간 상한은 그 단계 안에서 사유 코드로 바뀝니다. 영역이
끝나면 노드가 결과를 흘려보내고, 바깥은 앞 영역이 다 나올 때까지 붙잡았다가 영역 순서대로 냅니다.
"""

import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    MeetingGenerationService,
    Outcome,
    close_summary,
    require_relations,
)
from heymoa.infrastructure.observability import Callbacks
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver

__all__ = ["LangGraphMeetingGeneration"]

type _Emitted = tuple[AnalysisRegion, Outcome[RegionResult]]


class _State(TypedDict, total=False):
    job: MeetingAnalysisJobDto
    deadline: float | None
    relations: Outcome[RelationResultDto]
    summary: Outcome[SummaryResultDto]


class LangGraphMeetingGeneration:
    """`callbacks` 는 그래프 실행 하나의 trace 를 엽니다. 노드 안의 모델 호출과 안건 요약 그래프는 그
    아래로 이어지므로 그쪽에 같은 콜백을 또 주면 trace 에 두 번 남습니다."""

    def __init__(
        self,
        generation: MeetingGenerationService,
        callbacks: Callbacks = list,
        observer: MeetingAnalysisObserver | None = None,
    ) -> None:
        self._generation = generation
        self._callbacks = callbacks
        self._graph = _build_graph(generation, observer)

    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
        return await self._generation.find_failure(job)

    async def generate(self, job: MeetingAnalysisJobDto) -> AsyncGenerator[_Emitted]:
        """준비를 보고 이어서 영역을 만듭니다. 실행 소유권이 없는 벤치마크가 씁니다."""
        failure = await self.find_failure(job)
        async with aclosing(self.generate_regions(job, failure)) as outcomes:
            async for item in outcomes:
                yield item

    async def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[_Emitted]:
        """영역을 끝나는 대로 받아 앞 영역이 모두 나온 것부터 영역 순서대로 냅니다.

        내보낸 영역을 호출자가 보관하는 동안에도 아직 도는 영역은 계속 돕니다.
        """
        require_relations(job)
        order = [region for region in AnalysisRegion if region in job.requested]
        if failure is not None:
            for region in order:
                yield region, failure
            return
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "analyze-meeting",
            "metadata": {"run_key": str(job.run_id)},
        }
        state: _State = {"job": job, "deadline": self._generation.find_deadline()}
        held: dict[AnalysisRegion, Outcome[RegionResult]] = {}
        stream = self._graph.astream(state, config, stream_mode="custom", subgraphs=True)
        async with aclosing(stream) as chunks:
            async for _, (region, outcome) in chunks:
                held[region] = outcome
                while order and order[0] in held:
                    first = order.pop(0)
                    yield first, held.pop(first)


def _build_graph(
    generation: MeetingGenerationService, observer: MeetingAnalysisObserver | None
) -> Any:
    observe = _observing(observer)
    graph = StateGraph(_State)
    graph.add_node("evaluation", _evaluation_node(generation, observe))
    graph.add_node("gate", _gate_node)
    if generation.summary_follows_relations:
        lane = StateGraph(_State)
        lane.add_node("relations", _relations_node(generation, observe))
        lane.add_node("summary", _summary_on_node(generation, observe))
        lane.add_edge(START, "relations")
        lane.add_edge("relations", "summary")
        lane.add_edge("summary", END)
        graph.add_node("relations_lane", lane.compile())
        branches = ["relations_lane", "evaluation"]
    else:
        graph.add_node("relations", _relations_node(generation, observe))
        graph.add_node("summary", _summary_node(generation, observe))
        branches = ["relations", "evaluation", "summary"]
    for branch in branches:
        graph.add_edge(START, branch)
    graph.add_edge(branches, "gate")
    graph.add_edge("gate", END)
    return graph.compile()


type _Observe = Callable[[AnalysisRegion, float, Outcome[Any]], None]
"""영역 노드 하나가 시작한 시각과 결과를 받아 걸린 시간과 사유를 관측에 넘깁니다."""


def _observing(observer: MeetingAnalysisObserver | None) -> _Observe:
    def observe(region: AnalysisRegion, started: float, outcome: Outcome[Any]) -> None:
        if observer is not None:
            observer.report_region_node(region, time.perf_counter() - started, outcome)

    return observe


def _relations_node(generation: MeetingGenerationService, observe: _Observe) -> Any:
    async def node(state: _State) -> _State:
        job = state["job"]
        if AnalysisRegion.RELATIONS not in job.requested:
            return {}
        started = time.perf_counter()
        outcome = await generation.generate_relations(job, state["deadline"])
        observe(AnalysisRegion.RELATIONS, started, outcome)
        get_stream_writer()((AnalysisRegion.RELATIONS, outcome))
        return {"relations": outcome}

    return node


def _evaluation_node(generation: MeetingGenerationService, observe: _Observe) -> Any:
    async def node(state: _State) -> _State:
        job = state["job"]
        if AnalysisRegion.EVALUATION not in job.requested:
            return {}
        started = time.perf_counter()
        outcome = await generation.generate_evaluation(job, state["deadline"])
        observe(AnalysisRegion.EVALUATION, started, outcome)
        get_stream_writer()((AnalysisRegion.EVALUATION, outcome))
        return {}

    return node


def _summary_on_node(generation: MeetingGenerationService, observe: _Observe) -> Any:
    """관계가 실패하면 모델을 부르지 않습니다. `gate` 가 같은 사유로 닫습니다."""

    async def node(state: _State) -> _State:
        job = state["job"]
        relations = state.get("relations")
        if AnalysisRegion.SUMMARY not in job.requested or not isinstance(
            relations, RegionSuccessDto
        ):
            return {}
        started = time.perf_counter()
        outcome = await generation.generate_summary_on(job, relations.result, state["deadline"])
        observe(AnalysisRegion.SUMMARY, started, outcome)
        return {"summary": outcome}

    return node


def _summary_node(generation: MeetingGenerationService, observe: _Observe) -> Any:
    """관계와 함께 시작합니다. 관계가 실패해도 끝까지 돌고 `gate` 가 버립니다."""

    async def node(state: _State) -> _State:
        job = state["job"]
        if AnalysisRegion.SUMMARY not in job.requested:
            return {}
        started = time.perf_counter()
        outcome = await generation.generate_summary(job, state["deadline"])
        observe(AnalysisRegion.SUMMARY, started, outcome)
        return {"summary": outcome}

    return node


async def _gate_node(state: _State) -> _State:
    if AnalysisRegion.SUMMARY not in state["job"].requested:
        return {}
    summary = close_summary(state.get("relations"), state.get("summary"))
    get_stream_writer()((AnalysisRegion.SUMMARY, summary))
    return {"summary": summary}
