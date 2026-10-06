"""회의 뒤 분석 그래프. 영역을 서로 기다리지 않고 함께 돌리고 서버 순서대로 냅니다.

    START ─┬─ relations ───────┬→ END
           ├─ summary ─────────┤
           └─ item_enrichment ─┘

더 만들지 않는 EVALUATION 은 그래프 밖에서 모델 없이 닫습니다.

노드는 application 의 영역 단계만 부르고, 실패·시간 상한은 그 단계 안에서 사유 코드로 바뀝니다. 영역이
끝나면 노드가 결과를 흘려보내고, 바깥은 앞 영역이 다 나올 때까지 붙잡았다가 영역 순서대로 냅니다.
"""

import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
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
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    MeetingGenerationService,
    Outcome,
    retired_outcomes,
)
from heymoa.infrastructure.observability import Callbacks
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver

__all__ = ["LangGraphMeetingGeneration"]

type _Emitted = tuple[AnalysisRegion, Outcome[RegionResult]]


class _State(TypedDict, total=False):
    job: MeetingAnalysisJobDto
    deadline: float | None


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
        order = [region for region in AnalysisRegion if region in job.requested]
        held: dict[AnalysisRegion, Outcome[RegionResult]] = dict(retired_outcomes(job))
        if failure is not None:
            for region in order:
                yield region, held.get(region, failure)
            return
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "analyze-meeting",
            "metadata": {"run_key": str(job.run_id)},
        }
        for item in _release(order, held):
            yield item
        state: _State = {"job": job, "deadline": self._generation.find_deadline()}
        stream = self._graph.astream(state, config, stream_mode="custom")
        async with aclosing(stream) as chunks:
            async for region, outcome in chunks:
                held[region] = outcome
                for item in _release(order, held):
                    yield item


def _release(
    order: list[AnalysisRegion], held: dict[AnalysisRegion, Outcome[RegionResult]]
) -> Iterator[_Emitted]:
    """앞 영역이 모두 나온 것부터 영역 순서대로 꺼냅니다."""
    while order and order[0] in held:
        first = order.pop(0)
        yield first, held.pop(first)


def _build_graph(
    generation: MeetingGenerationService, observer: MeetingAnalysisObserver | None
) -> Any:
    observe = _observing(observer)
    regions: dict[AnalysisRegion, _Generate] = {
        AnalysisRegion.RELATIONS: generation.generate_relations,
        AnalysisRegion.SUMMARY: generation.generate_summary,
        AnalysisRegion.ITEM_ENRICHMENT: generation.generate_item_enrichment,
    }
    graph = StateGraph(_State)
    for region, generate in regions.items():
        name = region.value.lower()
        graph.add_node(name, _region_node(region, generate, observe))
        graph.add_edge(START, name)
        graph.add_edge(name, END)
    return graph.compile()


type _Generate = Callable[[MeetingAnalysisJobDto, float | None], Awaitable[Outcome[Any]]]
"""영역 하나를 한 판 기한 안에서 만드는 `MeetingGenerationService` 의 단계입니다."""

type _Observe = Callable[[AnalysisRegion, float, Outcome[Any]], None]
"""영역 노드 하나가 시작한 시각과 결과를 받아 걸린 시간과 사유를 관측에 넘깁니다."""


def _observing(observer: MeetingAnalysisObserver | None) -> _Observe:
    def observe(region: AnalysisRegion, started: float, outcome: Outcome[Any]) -> None:
        if observer is not None:
            observer.report_region_node(region, time.perf_counter() - started, outcome)

    return observe


def _region_node(region: AnalysisRegion, generate: _Generate, observe: _Observe) -> Any:
    """요청에 없는 영역이면 아무것도 하지 않습니다. 끝나면 결과를 흘려보냅니다."""

    async def node(state: _State) -> _State:
        job = state["job"]
        if region not in job.requested:
            return {}
        started = time.perf_counter()
        outcome = await generate(job, state["deadline"])
        observe(region, started, outcome)
        get_stream_writer()((region, outcome))
        return {}

    return node
