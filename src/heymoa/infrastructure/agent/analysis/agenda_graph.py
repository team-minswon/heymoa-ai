"""안건 요약 그래프. 경계 하나 → 안건 해석(처리 단위마다 Send)·결정 종합 → 조립.

    START → segment ─┬─ Send × 처리 단위 → read ─┐
                     └─ synthesize ──────────────┴→ assemble → END   (종합이 해석과 동시)
    START → segment → Send × 처리 단위 → read → synthesize → assemble → END   (종합이 해석 뒤)

노드는 application 의 순수 함수와 모델 호출만 부릅니다. 동시 실행 상한은 run config 의
`max_concurrency` 가 해석·종합을 합쳐 겁니다. 호출 단위 하나의 실패·시간 초과는 노드 안에서 그
단위의 대체 결과와 사유로 바꿔 나머지 단위를 막지 않고, 바깥 취소는 그대로 올립니다. 왜 노드 안에서
잡는지는 [ADR](../../../../../docs/decisions/2026-10-01-dag-flows-use-langgraph.md)에 있습니다.
"""

import asyncio
import operator
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Any, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaDraft,
    AgendaReadingDraft,
    AgendaReadingInput,
    AgendaSummary,
    DecisionSynthesisDraft,
    DecisionSynthesisInput,
    DroppedItems,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInput, MeetingProposal
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, MeetingRelation
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.meeting_agenda_readings import (
    AgendaReading,
    LeadSynthesis,
    build_fallback_reading,
    build_reading_input,
    to_lead_synthesis,
    to_reading,
    to_unit_failure,
    validate_agenda_starts,
)
from heymoa.application.services.meeting_agenda_summary import (
    build_summary,
    count_split_conclusions,
)
from heymoa.application.services.meeting_agendas import Agendas, build_agendas, order_proposals
from heymoa.application.services.meeting_lead_candidates import lead_candidates
from heymoa.infrastructure.observability import ABORTED, ERROR, OK, Callbacks, measure

__all__ = ["AgendaSummaryGenerator", "LangGraphAgendaSummarizer"]


# 모델 호출 port 와 그래프 상태 두 타입은 이 그래프만 쓰는 모양이라 구현과 함께 둡니다.
class AgendaSummaryGenerator(Protocol):
    """안건 요약의 모델 호출 셋입니다. 출력은 번호 그대로의 초안이고, 번호를 명제로 되돌리고 범위를
    검사하는 것은 부르는 쪽이 합니다. 사용자에게 보이는 글에 새어 나온 명제 번호는 지워서 돌려줍니다.
    시간 상한은 부르는 쪽이 두며, 파싱·호출 실패와 취소는 전파합니다."""

    async def segment_agendas(
        self, proposals: tuple[MeetingProposal, ...], run_id: Tsid
    ) -> tuple[AgendaDraft, ...]:
        """발화 순으로 늘어놓은 명제에서 안건이 시작하는 번호와 안건 제목을 받습니다."""
        ...

    async def read_agenda(self, inputs: AgendaReadingInput, run_id: Tsid) -> AgendaReadingDraft:
        """처리 단위 하나를 읽고 제목·설명·결론·남은 것을 받습니다."""
        ...

    async def synthesize_decisions(
        self, inputs: DecisionSynthesisInput, run_id: Tsid
    ) -> DecisionSynthesisDraft:
        """도입 후보에서 회의 제목 한 줄과 최종 결정 목록을 받습니다. 목록은 정책 상한 이하입니다."""
        ...


type _Reading = tuple[int, AgendaReading, UnitFailure | None]
"""처리 단위 순번, 해석(실패면 대체 결과), 대체 사유입니다."""


class _State(TypedDict, total=False):
    inputs: MeetingInput
    relations: tuple[MeetingRelation, ...]
    run_id: Tsid
    agendas: Agendas
    segmentation: UnitFailure | None
    segmentation_dropped: int
    readings: Annotated[list[_Reading], operator.add]
    synthesis: LeadSynthesis | None
    synthesis_failure: UnitFailure | None
    summary: AgendaSummary


class _ReadTask(TypedDict):
    inputs: MeetingInput
    agendas: Agendas
    run_id: Tsid
    unit: int


class LangGraphAgendaSummarizer:
    """`callbacks` 는 그래프 실행 하나의 trace 를 엽니다. 노드 안의 모델 호출은 그 아래로 이어지므로
    `generator` 에 같은 콜백을 또 주면 모델 호출이 trace 에 두 번 남습니다."""

    def __init__(
        self,
        generator: AgendaSummaryGenerator,
        policy: AgendaSummaryPolicy,
        callbacks: Callbacks = list,
    ) -> None:
        self._max_concurrency = policy.max_concurrency
        self._graph = _build_graph(generator, policy)
        self._callbacks = callbacks

    async def summarize_agendas(
        self, inputs: MeetingInput, relations: Sequence[MeetingRelation], run_id: Tsid
    ) -> AgendaSummary:
        callbacks = self._callbacks()
        config: RunnableConfig = {
            "callbacks": callbacks,
            "run_name": "summarize-meeting-agendas",
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.SUMMARY.value},
            "max_concurrency": self._max_concurrency,
        }
        with measure("meeting_agenda_summary", str(run_id), callbacks) as metrics:
            try:
                state = await self._graph.ainvoke(
                    {"inputs": inputs, "relations": tuple(relations), "run_id": run_id}, config
                )
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception:
                metrics.outcome = ERROR
                raise
            metrics.outcome = OK
            metrics.mark_output()
        summary: AgendaSummary = state["summary"]
        return summary


def _build_graph(generator: AgendaSummaryGenerator, policy: AgendaSummaryPolicy) -> Any:
    """종합을 해석과 동시에 돌리면 둘이 한 단계에 서고, 아니면 종합이 해석 뒤 단계에 섭니다."""
    seconds = policy.unit_timeout_seconds
    graph = StateGraph(_State)
    graph.add_node("segment", _segment_node(generator, policy, seconds))
    graph.add_node("read", _read_node(generator, seconds), input_schema=_ReadTask)
    graph.add_node("synthesize", _synthesize_node(generator, policy, seconds))
    graph.add_node("assemble", _assemble_node(policy))
    graph.add_edge(START, "segment")
    graph.add_conditional_edges("segment", _fan_out, ["read", "synthesize"])
    if policy.synthesize_with_reading:
        graph.add_edge("segment", "synthesize")
        graph.add_edge("read", "assemble")
    else:
        graph.add_edge("read", "synthesize")
    graph.add_edge("synthesize", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def _segment_node(
    generator: AgendaSummaryGenerator, policy: AgendaSummaryPolicy, seconds: float
) -> Any:
    """명제가 없으면 경계를 부르지 않습니다. 남는 경계가 없으면 개수로 자릅니다."""

    async def node(state: _State) -> _State:
        inputs = state["inputs"]
        ordered = order_proposals(inputs)
        kept: tuple[tuple[AgendaDraft, ...], int] | None = None
        failure: UnitFailure | None = None
        if ordered:

            async def segment() -> tuple[tuple[AgendaDraft, ...], int]:
                found = await generator.segment_agendas(ordered, state["run_id"])
                drafts = validate_agenda_starts(found, len(ordered))
                return drafts, len(found) - len(drafts)

            kept, failure = await _attempt(segment, seconds)
        drafts, dropped = kept or (None, 0)
        agendas = build_agendas(inputs, drafts, policy, state["relations"])
        return {"agendas": agendas, "segmentation": failure, "segmentation_dropped": dropped}

    return node


def _fan_out(state: _State) -> list[Send] | str:
    """처리 단위마다 해석을 하나씩 보냅니다. 단위가 없으면 바로 종합으로 갑니다."""
    agendas = state["agendas"]
    sends = [
        Send(
            "read",
            _ReadTask(inputs=state["inputs"], agendas=agendas, run_id=state["run_id"], unit=index),
        )
        for index in range(len(agendas.units))
    ]
    return sends or "synthesize"


def _read_node(generator: AgendaSummaryGenerator, seconds: float) -> Any:
    async def node(task: _ReadTask) -> _State:
        inputs, agendas = task["inputs"], task["agendas"]
        unit = agendas.units[task["unit"]]

        async def read() -> AgendaReading:
            draft = await generator.read_agenda(
                build_reading_input(inputs, agendas, unit), task["run_id"]
            )
            return to_reading(draft, unit)

        reading, failure = await _attempt(read, seconds)
        if reading is None:
            reading = build_fallback_reading(inputs, unit)
        return {"readings": [(task["unit"], reading, failure)]}

    return node


def _synthesize_node(
    generator: AgendaSummaryGenerator, policy: AgendaSummaryPolicy, seconds: float
) -> Any:
    """도입 후보가 없으면 부르지 않습니다. 해석과 같은 단계면 해석 결과가 아직 없어 결론 없이 종합합니다."""

    async def node(state: _State) -> _State:
        candidates = lead_candidates(state["inputs"], state["agendas"], policy)
        if not candidates:
            return {"synthesis": None, "synthesis_failure": None}
        conclusions = tuple(s for r in _ordered(state) for s in r.conclusions)

        async def synthesize() -> LeadSynthesis:
            draft = await generator.synthesize_decisions(
                DecisionSynthesisInput(candidates, conclusions), state["run_id"]
            )
            return to_lead_synthesis(draft, candidates)

        synthesis, failure = await _attempt(synthesize, seconds)
        return {"synthesis": synthesis, "synthesis_failure": failure}

    return node


def _assemble_node(policy: AgendaSummaryPolicy) -> Any:
    def node(state: _State) -> _State:
        agendas = state["agendas"]
        readings = _ordered(state)
        synthesis = state["synthesis"]
        result = build_summary(
            state["inputs"], state["relations"], agendas, readings, synthesis, policy
        )
        summary = AgendaSummary(
            result,
            state["segmentation"],
            tuple(failure for _, _, failure in sorted(state.get("readings", []), key=_unit)),
            state["synthesis_failure"],
            count_split_conclusions(agendas, readings),
            DroppedItems(
                state["segmentation_dropped"],
                sum(r.dropped for r in readings),
                synthesis.dropped if synthesis else 0,
            ),
        )
        return {"summary": summary}

    return node


def _ordered(state: _State) -> tuple[AgendaReading, ...]:
    """해석을 끝난 순서가 아니라 처리 단위 순서로 늘어놓습니다."""
    return tuple(reading for _, reading, _ in sorted(state.get("readings", []), key=_unit))


def _unit(reading: _Reading) -> int:
    return reading[0]


async def _attempt[T](
    call: Callable[[], Awaitable[T]], seconds: float
) -> tuple[T | None, UnitFailure | None]:
    """호출 단위 하나를 시간 상한 안에서 돌립니다. 실패하면 값 대신 사유를 돌려줍니다."""
    try:
        async with asyncio.timeout(seconds):
            return await call(), None
    except Exception as error:  # noqa: BLE001 — 단위 하나의 실패는 대체 결과로 멈추고 나머지는 계속 돕니다.
        return None, to_unit_failure(error)
