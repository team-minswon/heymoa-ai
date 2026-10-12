"""안건 요약 그래프. 회의 뒤 안건 확정 → 안건 해석(처리 단위마다 Send)·결정 종합 → 나뉜 안건의 조각 결론 대조 → 조립.

    START → agendas ─┬─ Send × 처리 단위 → read → gather ─┬─ Send × 나뉜 안건 → reconcile ─┐
                     │                                    └────────────────────────────────┴→ settle ─┐
                     └─ Send(맨 앞) → synthesize ─────────────────────────────────────────────────────┴→ assemble   (종합이 해석과 동시)
    START → agendas → Send × 처리 단위 → read → gather ─┬─ (reconcile) → settle ─┬→ assemble   (종합이 해석 뒤, 대조와 동시)
                                                        └─ synthesize ───────────┘

`agendas` 는 회의 뒤 확정(`MeetingAgendaSettlement`)으로 안건과 소속을 정합니다. 확정이 실패하면
회의 중 마지막 확정을, 그것도 없으면 개수로 자른 구간을 씁니다. `gather` 는 해석이 다 끝난 자리, `settle` 은 대조가 다 끝난 자리입니다. 대조할 안건이 없어도 `settle` 을
지나므로 조립이 해석·대조·종합을 모두 기다린 뒤 한 번 돕니다. 나뉘지 않은 안건은 대조를 지나지 않습니다.

노드는 application 의 순수 함수와 모델 호출만 부릅니다. 동시 실행 상한은 run config 의
`max_concurrency` 가 해석·종합·대조를 합쳐 겁니다. 해석과 함께 도는 종합은 해석보다 먼저 보내 그 상한의
첫 자리를 받습니다 — 요약의 마지막 단계라, 해석 뒤에 줄 서면 처리 단위가 상한보다 많은 회의에서 요약이 늦습니다. 호출 단위 하나의 실패·시간 초과는 노드 안에서 그
단위의 대체 결과와 사유로 바꿔 나머지 단위를 막지 않고, 바깥 취소는 그대로 올립니다. 왜 노드 안에서
잡는지는 [ADR](../../../../../docs/decisions/2026-10-01-dag-flows-use-langgraph.md)에 있습니다.
"""

import asyncio
import operator
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Annotated, Any, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.agendas import NoteAgendasDto
from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingDraftDto,
    AgendaReadingInputDto,
    AgendaSummaryDto,
    DecisionSynthesisDraftDto,
    DecisionSynthesisInputDto,
    DroppedItemsDto,
    ReconciliationDraftDto,
    ReconciliationInputDto,
    TopicOverviewDto,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import AgendaSummaryPolicy
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import (
    AgendaReading,
    LeadSynthesis,
    build_fallback_reading,
    build_reading_input,
    to_lead_synthesis,
    to_reading,
    to_unit_failure,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_reconciliation import (
    Reconciliation,
    apply_reconciliation,
    build_reconciliation_input,
    split_agendas,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_summary import build_summary
from heymoa.application.services.meeting_analysis.agenda.agendas import (
    Agendas,
    ProposalTimeline,
    build_agendas,
    build_settled_agendas,
)
from heymoa.application.services.meeting_analysis.agenda.lead_candidates import lead_candidates
from heymoa.infrastructure.observability import ABORTED, ERROR, OK, Callbacks, measure

__all__ = ["AgendaSummaryGenerator", "LangGraphAgendaSummarizer"]

# 250 줄을 넘지만 나누지 않습니다. 노드들이 그래프 상태 타입과 단위 실패 처리를 함께 써서, 나누면 그 둘을 공개면에 올려야 합니다.


# 모델 호출 port 와 그래프 상태 두 타입은 이 그래프만 쓰는 모양이라 구현과 함께 둡니다.
class AgendaSummaryGenerator(Protocol):
    """안건 요약의 모델 호출 셋입니다. 출력은 번호 그대로의 초안이고, 번호를 명제로 되돌리고 범위를
    검사하는 것은 부르는 쪽이 합니다. 사용자에게 보이는 글에 새어 나온 명제 번호는 지워서 돌려줍니다.
    시간 상한은 부르는 쪽이 두며, 파싱·호출 실패와 취소는 전파합니다."""

    async def read_agenda(
        self, inputs: AgendaReadingInputDto, run_id: Tsid
    ) -> AgendaReadingDraftDto:
        """처리 단위 하나를 읽고 제목·설명·결론·남은 것을 받습니다."""
        ...

    async def synthesize_decisions(
        self, inputs: DecisionSynthesisInputDto, run_id: Tsid
    ) -> DecisionSynthesisDraftDto:
        """회의 결정 후보에서 회의 제목 한 줄과 최종 결정 목록을 받습니다. 목록은 정책 상한 이하입니다."""
        ...

    async def reconcile_conclusions(
        self, inputs: ReconciliationInputDto, run_id: Tsid
    ) -> ReconciliationDraftDto:
        """나뉜 안건 하나의 조각 결론에서 뒤 결론으로 바뀐 앞 결론의 짝을 받습니다."""
        ...


type _Reading = tuple[int, AgendaReading, UnitFailure | None]
"""처리 단위 순번, 해석(실패면 대체 결과), 대체 사유입니다."""

type _Revision = tuple[int, AgendaReading]
"""대조가 고친 처리 단위 순번과 고친 해석입니다. 같은 순번의 해석을 대신합니다."""

type _Reconciled = tuple[int, Reconciliation | None, UnitFailure | None]
"""대조한 안건 순번, 대조 결과(실패면 None), 실패 사유입니다."""


class _State(TypedDict, total=False):
    inputs: MeetingInputDto
    run_id: Tsid
    agendas: Agendas
    segmentation: UnitFailure | None
    readings: Annotated[list[_Reading], operator.add]
    revisions: Annotated[list[_Revision], operator.add]
    reconciled: Annotated[list[_Reconciled], operator.add]
    synthesis: LeadSynthesis | None
    synthesis_failure: UnitFailure | None
    as_of: int
    summary: AgendaSummaryDto


class _ReadTask(TypedDict):
    inputs: MeetingInputDto
    agendas: Agendas
    run_id: Tsid
    unit: int


class _ReconcileTask(TypedDict):
    run_id: Tsid
    timeline: ProposalTimeline
    agenda: int
    pieces: tuple[tuple[int, AgendaReading], ...]
    """그 안건의 처리 단위 순번과 해석입니다. 처리 단위 순입니다."""


class LangGraphAgendaSummarizer:
    """`callbacks` 는 그래프 실행 하나의 trace 를 엽니다. 노드 안의 모델 호출은 그 아래로 이어지므로
    `generator` 에 같은 콜백을 또 주면 모델 호출이 trace 에 두 번 남습니다."""

    def __init__(
        self,
        generator: AgendaSummaryGenerator,
        policy: AgendaSummaryPolicy,
        settlement: MeetingAgendaSettlement,
        settle_seconds: float,
        callbacks: Callbacks = list,
    ) -> None:
        self._max_concurrency = policy.max_concurrency
        self._graph = _build_graph(generator, policy, settlement, settle_seconds)
        self._callbacks = callbacks

    async def summarize_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> AgendaSummaryDto:
        callbacks = self._callbacks()
        config: RunnableConfig = {
            "callbacks": callbacks,
            "run_name": "summarize-meeting-agendas",
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.SUMMARY.value},
            "max_concurrency": self._max_concurrency,
        }
        with measure("meeting_agenda_summary", str(run_id), callbacks) as metrics:
            try:
                state = await self._graph.ainvoke({"inputs": inputs, "run_id": run_id}, config)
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
) -> Any:
    """종합을 해석과 동시에 돌리거나 해석 뒤 대조와 동시에 돌립니다. 어느 쪽이든 조립이 대조와 종합을 함께 기다립니다."""
    seconds = policy.unit_timeout_seconds
    graph = StateGraph(_State)
    graph.add_node("agendas", _agendas_node(settlement, settle_seconds, policy))
    graph.add_node("read", _read_node(generator, seconds), input_schema=_ReadTask)
    graph.add_node("gather", _pass)
    graph.add_node("reconcile", _reconcile_node(generator, seconds), input_schema=_ReconcileTask)
    graph.add_node("settle", _pass)
    graph.add_node("synthesize", _synthesize_node(generator, policy, seconds))
    graph.add_node("assemble", _assemble_node(policy))
    graph.add_edge(START, "agendas")
    graph.add_conditional_edges("agendas", _fan_out(policy), ["read", "gather", "synthesize"])
    graph.add_edge("read", "gather")
    graph.add_conditional_edges("gather", _reconcile_fan_out(policy), ["reconcile", "settle"])
    graph.add_edge("reconcile", "settle")
    if not policy.synthesize_with_reading:
        # 종합은 대조를 기다리지 않습니다 — 결론이 엇갈리면 뒤쪽을 쓰는 규칙을 종합이 따로 지킵니다
        graph.add_edge("gather", "synthesize")
    graph.add_edge(["settle", "synthesize"], "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def _pass(state: _State) -> _State:
    """앞 단계가 다 끝난 것을 기다리는 자리입니다. 상태는 바꾸지 않습니다."""
    return {}


def _agendas_node(
    settlement: MeetingAgendaSettlement, seconds: float, policy: AgendaSummaryPolicy
) -> Any:
    """회의 뒤 확정으로 안건과 소속을 정합니다. 확정이 실패하면 회의 중 마지막 확정, 그것도 없으면 개수로 자릅니다.

    명제가 없는 회의는 확정을 부르지 않고 회의 중 마지막 확정을 그대로 씁니다.
    """

    async def node(state: _State) -> _State:
        inputs, run_id = state["inputs"], state["run_id"]
        timeline = ProposalTimeline.of(inputs)
        as_of = max((u.sequence for u in inputs.utterances), default=0)
        # 안건 행을 못 읽으면 분석을 실패시켜 기존 재시도에 맡깁니다. 덮어쓸 행을 모른 채 쓰면 안건 id 를 잃습니다
        prior = await settlement.load_prior(inputs.note_id)

        async def run() -> NoteAgendasDto:
            settled = await settlement.settle_agendas(prior, inputs, as_of, str(run_id))
            if settled is None:
                raise ValueError("회의 뒤 안건 확정이 빈 답으로 끝났습니다")
            return settled

        settled, failure = (None, None)
        if timeline.ordered:
            settled, failure = await _attempt(run, seconds)
        agendas = _pick_agendas(timeline, settled, prior, policy)
        return {"agendas": agendas, "segmentation": failure, "as_of": _as_of(settled, prior, as_of)}

    return node


def _pick_agendas(
    timeline: ProposalTimeline,
    settled: NoteAgendasDto | None,
    prior: NoteAgendasDto,
    policy: AgendaSummaryPolicy,
) -> Agendas:
    """회의 뒤 확정 → 회의 중 마지막 확정 → 개수로 자른 구간 순으로 고릅니다.

    회의 중 확정이 「안건 없음」으로 끝났어도 확정한 결과이므로 그대로 씁니다. 확정한 적이 없을 때만 자릅니다.
    """
    chosen = settled or (prior if prior.as_of_sequence is not None else None)
    if chosen is None:
        return build_agendas(timeline, policy)
    return build_settled_agendas(timeline, chosen, policy)


def _as_of(settled: NoteAgendasDto | None, prior: NoteAgendasDto, end: int) -> int:
    """고른 안건이 실제로 반영한 발화입니다. 회의 중 확정으로 물러섰으면 그 확정의 sequence 입니다.

    회의 끝을 싣으면 화면이 그 뒤 명제를 「확정이 보고도 어디에도 넣지 않은 명제」로 읽습니다.
    """
    if settled is not None:
        return settled.as_of_sequence or end
    if prior.as_of_sequence is not None:
        return prior.as_of_sequence
    return end


def _fan_out(policy: AgendaSummaryPolicy) -> Callable[[_State], list[Send | str]]:
    """처리 단위마다 해석을 하나씩 보냅니다. 단위가 없으면 해석이 끝난 자리로 바로 갑니다.

    종합을 해석과 함께 돌리면 종합을 맨 앞에 보냅니다. 보낸 순서대로 동시 실행 상한의 자리를 받습니다.
    """

    def route(state: _State) -> list[Send | str]:
        agendas = state["agendas"]
        reads: list[Send | str] = [
            Send(
                "read",
                _ReadTask(
                    inputs=state["inputs"], agendas=agendas, run_id=state["run_id"], unit=index
                ),
            )
            for index in range(len(agendas.units))
        ]
        first: list[Send | str] = (
            [Send("synthesize", state)] if policy.synthesize_with_reading else []
        )
        return [*first, *(reads or ["gather"])]

    return route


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
            reading = build_fallback_reading(agendas, unit)
        return {"readings": [(task["unit"], reading, failure)]}

    return node


def _reconcile_fan_out(policy: AgendaSummaryPolicy) -> Callable[[_State], list[Send] | str]:
    """결론이 둘 이상의 처리 단위에서 나온 안건마다 대조를 하나씩 보냅니다. 끄면 보내지 않습니다."""

    def route(state: _State) -> list[Send] | str:
        if not policy.reconcile_split_conclusions:
            return "settle"
        readings = _raw_readings(state)
        units = state["agendas"].units
        sends = [
            Send(
                "reconcile",
                _ReconcileTask(
                    run_id=state["run_id"],
                    timeline=state["agendas"].timeline,
                    agenda=agenda,
                    pieces=tuple(
                        (index, reading)
                        for index, (unit, reading) in enumerate(zip(units, readings, strict=True))
                        if unit.agenda == agenda
                    ),
                ),
            )
            for agenda in split_agendas(state["agendas"], readings)
        ]
        return sends or "settle"

    return route


def _reconcile_node(generator: AgendaSummaryGenerator, seconds: float) -> Any:
    """대조가 실패하면 조각 해석을 그대로 둡니다. 지금처럼 조각 결론을 모두 합치는 자리로 돌아갑니다."""

    async def node(task: _ReconcileTask) -> _State:
        units = tuple(index for index, _ in task["pieces"])
        pieces = tuple(reading for _, reading in task["pieces"])

        async def reconcile() -> Reconciliation:
            request = build_reconciliation_input(pieces, task["timeline"])
            draft = await generator.reconcile_conclusions(request, task["run_id"])
            return apply_reconciliation(draft, request, pieces)

        result, failure = await _attempt(reconcile, seconds)
        revisions = list(zip(units, result.pieces, strict=True)) if result else []
        return {"revisions": revisions, "reconciled": [(task["agenda"], result, failure)]}

    return node


def _synthesize_node(
    generator: AgendaSummaryGenerator, policy: AgendaSummaryPolicy, seconds: float
) -> Any:
    """회의 결정 후보도 안건 해석도 없으면 부르지 않습니다. 해석과 같은 단계면 해석 결과가 아직 없어 결론 없이 종합합니다."""

    async def node(state: _State) -> _State:
        candidates = lead_candidates(state["inputs"], state["agendas"], policy)
        topics = _topics(state)
        if not candidates and not topics:
            return {"synthesis": None, "synthesis_failure": None}
        conclusions = tuple(s for r in _ordered(state) for s in r.conclusions)

        async def synthesize() -> LeadSynthesis:
            draft = await generator.synthesize_decisions(
                DecisionSynthesisInputDto(candidates, conclusions, topics), state["run_id"]
            )
            return to_lead_synthesis(draft, candidates)

        synthesis, failure = await _attempt(synthesize, seconds)
        return {"synthesis": synthesis, "synthesis_failure": failure}

    return node


def _assemble_node(policy: AgendaSummaryPolicy) -> Any:
    def node(state: _State) -> _State:
        agendas = state["agendas"]
        readings = _ordered(state)
        reconciled = sorted(state.get("reconciled", []), key=_agenda)
        synthesis = state["synthesis"]
        result = replace(
            build_summary(state["inputs"], agendas, readings, synthesis, policy),
            as_of_sequence=state["as_of"],
        )
        summary = AgendaSummaryDto(
            result,
            state["segmentation"],
            tuple(failure for _, _, failure in sorted(state.get("readings", []), key=_unit)),
            state["synthesis_failure"],
            len(split_agendas(agendas, _raw_readings(state))),
            DroppedItemsDto(
                sum(r.dropped for r in readings),
                synthesis.dropped if synthesis else 0,
                sum(result.dropped for _, result, _ in reconciled if result),
            ),
            tuple(failure for _, _, failure in reconciled),
            sum(result.changed for _, result, _ in reconciled if result),
        )
        return {"summary": summary}

    return node


def _topics(state: _State) -> tuple[TopicOverviewDto, ...]:
    """회의 한 문장의 재료입니다. 안건마다 확정 제목(없으면 해석 제목)과 그 안건 조각들의 설명·남은 일을 모읍니다."""
    agendas, readings = state["agendas"], _ordered(state)
    topics = []
    for index, segment in enumerate(agendas.segments, start=1):
        mine = [r for unit, r in zip(agendas.units, readings, strict=False) if unit.agenda == index]
        title = segment.title or next((r.title for r in mine if r.title), None)
        if title is None or not mine:
            continue
        topics.append(
            TopicOverviewDto(
                title,
                tuple(s.text for r in mine for s in r.description),
                tuple(s.text for r in mine for s in r.open_items),
            )
        )
    return tuple(topics)


def _ordered(state: _State) -> tuple[AgendaReading, ...]:
    """처리 단위 순서의 해석에 대조가 고친 것을 덮습니다."""
    revised = dict(state.get("revisions", []))
    return tuple(revised.get(index, reading) for index, reading in enumerate(_raw_readings(state)))


def _raw_readings(state: _State) -> tuple[AgendaReading, ...]:
    """해석을 끝난 순서가 아니라 처리 단위 순서로 늘어놓습니다. 대조 전의 해석입니다."""
    return tuple(reading for _, reading, _ in sorted(state.get("readings", []), key=_unit))


def _unit(reading: _Reading) -> int:
    return reading[0]


def _agenda(reconciled: _Reconciled) -> int:
    return reconciled[0]


async def _attempt[T](
    call: Callable[[], Awaitable[T]], seconds: float
) -> tuple[T | None, UnitFailure | None]:
    """호출 단위 하나를 시간 상한 안에서 돌립니다. 실패하면 값 대신 사유를 돌려줍니다."""
    try:
        async with asyncio.timeout(seconds):
            return await call(), None
    except Exception as error:  # noqa: BLE001 — 단위 하나의 실패는 대체 결과로 멈추고 나머지는 계속 돕니다.
        return None, to_unit_failure(error)
