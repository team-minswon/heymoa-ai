"""회의 뒤 분석 그래프. 영역을 서로 기다리지 않고 함께 돌리고 끝나는 대로 냅니다.

    START → settle ─┬─ summary ─────────────────────────────────────────┬→ END
                    ├─ relations [ project ∥ meeting_links ∥ agenda_links ] ┤
                    └─ item_enrichment ──────────────────────────────────┘

회의 뒤 안건 확정(`settle`)은 요약과 회의 간 안건 이어짐이 함께 씁니다. 이어짐이 가리키는 새 안건 ref 가 같은
요청 SUMMARY 의 sections ref 와 같아야 해서 확정은 한 번만 합니다. 그래프는 단계마다 모든 노드를 기다리므로 영역
셋을 확정 뒤 한 단계에 두고, RELATIONS 의 세 갈래는 그 노드 안의 하위 그래프에서 함께 돕니다. 영역 노드 하나가 다른
영역을 기다리는 간선을 더하면 먼저 끝난 영역이 늦게 나갑니다.

더 만들지 않는 EVALUATION 은 그래프 밖에서 모델 없이 닫습니다.
"""

import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto, MeetingLinkDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RelationResultDto,
)
from heymoa.application.services.meeting_analysis.agenda.meeting_agendas import SettledAgendas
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
    started: float
    settled: SettledAgendas | RegionFailureDto
    project: Outcome[RelationResultDto]
    meeting_links: tuple[MeetingLinkDto, ...]
    agenda_links: tuple[AgendaLinkDto, ...]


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
        """영역을 끝나는 대로 냅니다. 더 만들지 않는 영역은 먼저 냅니다.

        내보낸 영역을 호출자가 보관하는 동안에도 아직 도는 영역은 계속 돕니다.
        """
        retired = retired_outcomes(job)
        if failure is not None:
            for region in AnalysisRegion:
                if region in job.requested:
                    yield region, retired.get(region, failure)
            return
        for item in retired.items():
            yield item
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "analyze-meeting",
            "metadata": {"run_key": str(job.run_id)},
        }
        state: _State = {
            "job": job,
            "deadline": self._generation.find_deadline(),
            "started": time.perf_counter(),
        }
        stream = self._graph.astream(state, config, stream_mode="custom")
        async with aclosing(stream) as chunks:
            async for item in chunks:
                yield item


def _build_graph(
    generation: MeetingGenerationService, observer: MeetingAnalysisObserver | None
) -> Any:
    observe = _observing(observer)
    graph = StateGraph(_State)
    graph.add_node("settle", _settle_node(generation))
    graph.add_node("summary", _summary_node(generation, observe))
    graph.add_node("relations", _relations_node(_build_relations_graph(generation), observe))
    graph.add_node(
        "item_enrichment",
        _region_node(AnalysisRegion.ITEM_ENRICHMENT, generation.generate_item_enrichment, observe),
    )
    graph.add_edge(START, "settle")
    for region in ("summary", "relations", "item_enrichment"):
        graph.add_edge("settle", region)
        graph.add_edge(region, END)
    return graph.compile()


def _build_relations_graph(generation: MeetingGenerationService) -> Any:
    """프로젝트 대비 · 명제 연결 · 안건 이어짐을 함께 돌리고 셋이 모이면 끝납니다."""
    graph = StateGraph(_State)
    graph.add_node("project_relations", _project_node(generation))
    graph.add_node("meeting_links", _meeting_links_node(generation))
    graph.add_node("agenda_links", _agenda_links_node(generation))
    for branch in ("project_relations", "meeting_links", "agenda_links"):
        graph.add_edge(START, branch)
        graph.add_edge(branch, END)
    return graph.compile()


def _settle_node(generation: MeetingGenerationService) -> Any:
    """SUMMARY 가 있으면 확정하고, RELATIONS 만 있으면 저장된 안건을 읽습니다."""

    async def node(state: _State) -> _State:
        job = state["job"]
        if not {AnalysisRegion.SUMMARY, AnalysisRegion.RELATIONS} & set(job.requested):
            return {}
        return {"settled": await generation.settle_agendas(job, state["deadline"])}

    return node


def _summary_node(generation: MeetingGenerationService, observe: "_Observe") -> Any:
    async def node(state: _State) -> _State:
        job = state["job"]
        if AnalysisRegion.SUMMARY not in job.requested:
            return {}
        outcome = await generation.generate_summary(job, state["deadline"], state.get("settled"))
        observe(AnalysisRegion.SUMMARY, state["started"], outcome)
        get_stream_writer()((AnalysisRegion.SUMMARY, outcome))
        return {}

    return node


def _agenda_links_node(generation: MeetingGenerationService) -> Any:
    async def node(state: _State) -> _State:
        links = await generation.link_agendas(state["job"], state["deadline"], state.get("settled"))
        return {"agenda_links": links}

    return node


def _meeting_links_node(generation: MeetingGenerationService) -> Any:
    async def node(state: _State) -> _State:
        return {"meeting_links": await generation.link_meetings(state["job"], state["deadline"])}

    return node


def _project_node(generation: MeetingGenerationService) -> Any:
    async def node(state: _State) -> _State:
        return {"project": await generation.generate_relations(state["job"], state["deadline"])}

    return node


def _relations_node(branches: Any, observe: "_Observe") -> Any:
    """세 갈래가 다 끝나면 프로젝트 대비에 회의 간 연결을 더해 RELATIONS 를 냅니다."""

    async def node(state: _State, config: RunnableConfig) -> _State:
        if AnalysisRegion.RELATIONS not in state["job"].requested:
            return {}
        done: _State = await branches.ainvoke(state, config)
        outcome = MeetingGenerationService.with_links(
            done["project"], done.get("meeting_links", ()), done.get("agenda_links", ())
        )
        observe(AnalysisRegion.RELATIONS, state["started"], outcome)
        get_stream_writer()((AnalysisRegion.RELATIONS, outcome))
        return {}

    return node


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
