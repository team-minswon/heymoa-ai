"""안건 확정 → 안건마다 병렬 해석 → 헤드라인·정리 → SUMMARY 조립입니다.

모든 해석을 모은 뒤에만 정리를 시작합니다. 단위 실패는 사유와 빈 요약으로 격리하고 취소는 전파합니다.
"""

import asyncio
import operator
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from typing import Annotated, Any, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingInputDto,
    AgendaSummaryDto,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, SettledAgendas
from heymoa.application.dto.meeting_analysis.summary import AgendaSectionDto, SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.application.services.meeting_analysis.agenda.agenda_summary import (
    build_fallback_section,
    build_overview_input,
    build_section,
    build_summary,
)
from heymoa.application.services.meeting_analysis.agenda.meeting_agendas import (
    attempt_unit,
    load_meeting_agendas,
    settle_meeting_agendas,
)
from heymoa.infrastructure.agent.analysis.outputs.summary_text import clean_summary_text
from heymoa.infrastructure.observability import ABORTED, ERROR, OK, measure
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

__all__ = ["AgendaSummaryGenerator", "LangGraphAgendaSummarizer"]


# 두 호출 port와 상태 타입은 이 요약 그래프 안에서만 사용합니다.
class AgendaSummaryGenerator(Protocol):
    async def read_prose(self, inputs: AgendaReadingInputDto, run_id: Tsid) -> AgendaProseDraftDto:
        """안건 전체의 제목·핵심 요약·근거 번호를 받습니다. 본문은 거르며 파싱 실패와 취소는 전파합니다."""
        ...

    async def write_overview(
        self, inputs: MeetingOverviewInputDto, run_id: Tsid
    ) -> MeetingOverviewDraftDto:
        """안건 해석과 코드가 고른 결정·열린 질문에서 헤드라인·정리를 받습니다. 파싱 실패와 취소는 전파합니다."""
        ...


type _Reading = tuple[int, AgendaSectionDto, UnitFailure | None, int]


class _State(TypedDict, total=False):
    inputs: MeetingInputDto
    run_id: Tsid
    agendas: Agendas
    segmentation: UnitFailure | None
    as_of: int
    readings: Annotated[list[_Reading], operator.add]
    result: SummaryResultDto
    overview_failure: UnitFailure | None
    summary: AgendaSummaryDto


class _ReadTask(TypedDict):
    inputs: MeetingInputDto
    agendas: Agendas
    run_id: Tsid
    ordinal: int


class LangGraphAgendaSummarizer:
    def __init__(
        self,
        generator: AgendaSummaryGenerator,
        policy: AgendaSummaryPolicy,
        settlement: MeetingAgendaSettlement,
        settle_seconds: float,
        *,
        summary: SummaryPhrases,
        call_limit: AbstractAsyncContextManager[object] | None = None,
    ) -> None:
        self._max_concurrency = policy.max_concurrency
        self._settle = (settlement, settle_seconds, policy)
        self._call_limit = call_limit
        self._graph = _build_graph(
            generator, policy, settlement, settle_seconds, summary, call_limit
        )

    async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
        settlement, seconds, policy = self._settle
        return await settle_meeting_agendas(
            settlement, inputs, run_id, seconds, policy, self._call_limit
        )

    async def load_agendas(self, inputs: MeetingInputDto) -> SettledAgendas:
        settlement, _, policy = self._settle
        return await load_meeting_agendas(settlement, inputs, policy)

    async def summarize_agendas(
        self,
        inputs: MeetingInputDto,
        run_id: Tsid,
        settled: SettledAgendas | None = None,
    ) -> AgendaSummaryDto:
        config: RunnableConfig = {
            "run_name": "summarize-meeting-agendas",
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.SUMMARY.value},
            "max_concurrency": self._max_concurrency,
        }
        with measure("meeting_agenda_summary", str(run_id)) as metrics:
            try:
                start: _State = {"inputs": inputs, "run_id": run_id}
                if settled is not None:
                    start |= _settled_state(settled)
                state = await self._graph.ainvoke(start, config)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception:
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
        summary: AgendaSummaryDto = state["summary"]
        return summary


def _build_graph(
    generator: AgendaSummaryGenerator,
    policy: AgendaSummaryPolicy,
    settlement: MeetingAgendaSettlement,
    settle_seconds: float,
    summary: SummaryPhrases,
    call_limit: AbstractAsyncContextManager[object] | None,
) -> Any:
    graph = StateGraph(_State)
    graph.add_node("agendas", _agendas_node(settlement, settle_seconds, policy, call_limit))
    graph.add_node(
        "read",
        _read_node(generator, policy.unit_timeout_seconds, summary, call_limit),
        input_schema=_ReadTask,
    )
    graph.add_node(
        "overview", _overview_node(generator, policy.unit_timeout_seconds, summary, call_limit)
    )
    graph.add_node("assemble", _assemble)
    graph.add_edge(START, "agendas")
    graph.add_conditional_edges("agendas", _fan_out, ["read", "overview"])
    graph.add_edge("read", "overview")
    graph.add_edge("overview", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def _agendas_node(
    settlement: MeetingAgendaSettlement,
    seconds: float,
    policy: AgendaSummaryPolicy,
    call_limit: AbstractAsyncContextManager[object] | None,
) -> Any:
    async def node(state: _State) -> _State:
        if "agendas" in state:
            return {}
        settled = await settle_meeting_agendas(
            settlement, state["inputs"], state["run_id"], seconds, policy, call_limit
        )
        return _settled_state(settled)

    return node


def _settled_state(settled: SettledAgendas) -> _State:
    return {
        "agendas": settled.agendas,
        "segmentation": settled.segmentation,
        "as_of": settled.as_of,
    }


def _fan_out(state: _State) -> list[Send] | str:
    sends = [
        Send(
            "read",
            _ReadTask(
                inputs=state["inputs"],
                agendas=state["agendas"],
                run_id=state["run_id"],
                ordinal=ordinal,
            ),
        )
        for ordinal, segment in enumerate(state["agendas"].segments, 1)
        if segment.proposals
    ]
    return sends or "overview"


def _read_node(
    generator: AgendaSummaryGenerator,
    seconds: float,
    summary: SummaryPhrases,
    call_limit: AbstractAsyncContextManager[object] | None,
) -> Any:
    async def node(task: _ReadTask) -> _State:
        agendas, ordinal = task["agendas"], task["ordinal"]
        segment = agendas.segments[ordinal - 1]

        async def read() -> tuple[AgendaSectionDto, int]:
            draft = await generator.read_prose(
                AgendaReadingInputDto(
                    task["inputs"], tuple(agendas.proposals[ref] for ref in segment.proposals)
                ),
                task["run_id"],
            )
            return build_section(agendas, ordinal, draft)

        result, failure = await attempt_unit(read, seconds, call_limit)
        section, dropped = (
            result if result is not None else (_fallback_section(agendas, ordinal, summary), 0)
        )
        return {"readings": [(ordinal, section, failure, dropped)]}

    return node


def _fallback_section(agendas: Agendas, ordinal: int, summary: SummaryPhrases) -> AgendaSectionDto:
    untitled = summary.untitled(ordinal)
    section = build_fallback_section(agendas, ordinal, untitled)
    if agendas.segments[ordinal - 1].title:
        return section
    return replace(section, title=clean_summary_text(section.title, summary.language) or untitled)


def _sections(state: _State, summary: SummaryPhrases) -> tuple[AgendaSectionDto, ...]:
    read = {ordinal: section for ordinal, section, _, _ in state.get("readings", [])}
    return tuple(
        read[ordinal]
        if segment.proposals
        else _fallback_section(state["agendas"], ordinal, summary)
        for ordinal, segment in enumerate(state["agendas"].segments, 1)
    )


def _overview_node(
    generator: AgendaSummaryGenerator,
    seconds: float,
    summary: SummaryPhrases,
    call_limit: AbstractAsyncContextManager[object] | None,
) -> Any:
    async def node(state: _State) -> _State:
        sections = _sections(state, summary)
        inputs = build_overview_input(state["inputs"], sections)
        if not inputs.agendas:
            return {
                "result": build_summary(sections, None, state["as_of"]),
                "overview_failure": None,
            }

        async def generate() -> SummaryResultDto:
            draft = await generator.write_overview(inputs, state["run_id"])
            return build_summary(sections, draft, state["as_of"])

        result, failure = await attempt_unit(generate, seconds, call_limit)
        return {
            "result": result
            if result is not None
            else build_summary(sections, None, state["as_of"]),
            "overview_failure": failure,
        }

    return node


def _assemble(state: _State) -> _State:
    readings = sorted(state.get("readings", []), key=lambda item: item[0])
    return {
        "summary": AgendaSummaryDto(
            state["result"],
            state["segmentation"],
            tuple(failure for _, _, failure, _ in readings),
            state["overview_failure"],
            sum(dropped for _, _, _, dropped in readings),
        )
    }
