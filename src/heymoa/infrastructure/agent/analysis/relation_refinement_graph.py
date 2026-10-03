"""회의 뒤 관계 다듬기 그래프. 원장 초안 → 덩어리 → 호출마다 Send → 한 나무로 조립.

    START → inherit → plan ─┬─ Send × 호출(덩어리 다듬기·혼자인 명제 잇기·대표끼리 잇기) → link ─┬→ assemble → END
                            └────────────────────────────── 호출이 없으면 ──────────────────────┘

세 갈래 호출은 서로의 결과를 읽지 않아 한 단계에서 함께 돕니다. 노드는 application 의 순수 함수와 원장 읽기·
모델 호출만 부릅니다. 동시 실행 상한은 run config 의 `max_concurrency` 가 겁니다. 원장 읽기 실패는 초안 없이
같은 길로 가고, 호출 하나의 실패·시간 초과는 그 덩어리의 초안을 남깁니다. 둘 다 보고에 실려 바깥이 관측에
그립니다. 바깥 취소는 그대로 올립니다(`docs/decisions/2026-10-01-dag-flows-use-langgraph.md`).
"""

import asyncio
import operator
from dataclasses import dataclass
from typing import Annotated, Any, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.refinement import (
    InheritedRelationsDto,
    LinkDraftsDto,
    LinkInputDto,
    LinkOutcomeDto,
    RefinedRelationsDto,
    RelationClusterDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.proposal_index import ProposalIndexReader
from heymoa.application.interfaces.relations import RelationEventRepository
from heymoa.application.policies.classification import RetrievalPolicy
from heymoa.application.policies.meeting_analysis import RelationRefinementPolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import to_unit_failure
from heymoa.application.services.meeting_analysis.relations.assembly import assemble_relations
from heymoa.application.services.meeting_analysis.relations.ranking import (
    rank_representatives,
    related_probes,
)
from heymoa.application.services.meeting_analysis.relations.refinement import (
    build_link_inputs,
    inherit_relations,
    plan_clusters,
)
from heymoa.infrastructure.observability import Callbacks
from heymoa.infrastructure.observability.step_timing import StepReport, timed, timing_steps

__all__ = ["LangGraphRelationRefiner", "RelatedRanking", "RelationLinkGenerator"]


class RelationLinkGenerator(Protocol):
    async def link_relations(self, inputs: LinkInputDto, run_id: Tsid) -> LinkDraftsDto:
        """호출 하나의 부모 판정을 번호 그대로의 초안으로 받습니다. 파싱·호출 실패와 취소는 전파합니다."""
        ...


class _State(TypedDict, total=False):
    inputs: MeetingInputDto
    run_id: Tsid
    inherited: InheritedRelationsDto
    ledger_failed: bool
    clusters: tuple[RelationClusterDto, ...]
    calls: tuple[LinkInputDto, ...]
    outcomes: Annotated[list[tuple[int, LinkOutcomeDto]], operator.add]
    refined: RefinedRelationsDto


class _Task(TypedDict):
    call: LinkInputDto
    index: int
    run_id: Tsid


@dataclass(frozen=True, slots=True)
class RelatedRanking:
    """혼자인 명제의 후보를 실시간 관계와 같은 색인·같은 RRF 가중치로 세웁니다."""

    index: ProposalIndexReader
    policy: RetrievalPolicy


class LangGraphRelationRefiner:
    """`callbacks` 는 그래프 실행 하나의 trace 를 엽니다. 노드 안의 모델 호출은 그 아래로 이어집니다.

    `ledger` 가 없으면 초안 없이 다듬습니다. `ranking` 이 없으면 혼자인 명제의 후보를 가까운 범위로만
    줄입니다. 실시간 원장과 색인이 없는 벤치마크가 그렇게 돕니다.
    """

    def __init__(
        self,
        generator: RelationLinkGenerator,
        relations: RelationPolicy,
        limits: RelationRefinementPolicy,
        ledger: RelationEventRepository | None = None,
        ranking: RelatedRanking | None = None,
        callbacks: Callbacks = list,
        report_steps: StepReport = lambda _run, _seconds: None,
    ) -> None:
        self._max_concurrency = limits.max_concurrency
        self._graph = _build_graph(generator, relations, limits, ledger, ranking)
        self._callbacks = callbacks
        self._report_steps = report_steps
        """단계(원장 읽기·계획·호출·조립)별 시간을 관측에 넘깁니다."""

    async def refine_relations(self, inputs: MeetingInputDto, run_id: Tsid) -> RefinedRelationsDto:
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "refine-meeting-relations",
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.RELATIONS.value},
            "max_concurrency": self._max_concurrency,
        }
        async with timing_steps(self._report_steps, run_id):
            state = await self._graph.ainvoke({"inputs": inputs, "run_id": run_id}, config)
        refined: RefinedRelationsDto = state["refined"]
        return refined


def _build_graph(
    generator: RelationLinkGenerator,
    relations: RelationPolicy,
    limits: RelationRefinementPolicy,
    ledger: RelationEventRepository | None,
    ranking: RelatedRanking | None,
) -> Any:
    graph = StateGraph(_State)
    graph.add_node("inherit", timed("inherit", _inherit_node(ledger, relations)))
    graph.add_node("plan", timed("plan", _plan_node(relations, limits, ranking)))
    graph.add_node(
        "link",
        timed("link", _link_node(generator, limits.unit_timeout_seconds)),
        input_schema=_Task,
    )
    graph.add_node("assemble", timed("assemble", _assemble_node(relations)))
    graph.add_edge(START, "inherit")
    graph.add_edge("inherit", "plan")
    graph.add_conditional_edges("plan", _fan_out, ["link", "assemble"])
    graph.add_edge("link", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


def _inherit_node(ledger: RelationEventRepository | None, relations: RelationPolicy) -> Any:
    """원장을 못 읽으면 초안 없이 같은 길로 갑니다. 실패는 보고에 남습니다."""

    async def node(state: _State) -> _State:
        if ledger is None:
            return {"inherited": InheritedRelationsDto(()), "ledger_failed": False}
        inputs = state["inputs"]
        try:
            states = await ledger.find_states_by_note_id(inputs.note_id)
        except Exception:  # noqa: BLE001 — 원장은 초안의 출처일 뿐이라 못 읽어도 다듬기는 섭니다.
            return {"inherited": InheritedRelationsDto(()), "ledger_failed": True}
        return {"inherited": inherit_relations(states, inputs, relations), "ledger_failed": False}

    return node


def _plan_node(
    relations: RelationPolicy, limits: RelationRefinementPolicy, ranking: RelatedRanking | None
) -> Any:
    """색인을 못 읽으면 가까운 범위 후보만으로 같은 길을 갑니다."""

    async def node(state: _State) -> _State:
        inputs, inherited = state["inputs"], state["inherited"]
        clusters, alone = plan_clusters(inputs, (*inherited.approved, *inherited.drafts))
        retrieved: dict[ProposalReferenceDto, tuple[ProposalReferenceDto, ...]] = {}
        if ranking is not None and alone and clusters:
            try:
                measured = await ranking.index.find_related_scores(
                    inputs.note_id, related_probes(inputs, alone)
                )
                retrieved = rank_representatives(inputs, alone, clusters, measured, ranking.policy)
            except Exception:  # noqa: BLE001 — 색인은 후보를 좁히는 보조라 못 읽어도 다듬기는 섭니다.
                retrieved = {}
        calls = build_link_inputs(inputs, clusters, alone, relations, limits, retrieved)
        return {"clusters": clusters, "calls": calls}

    return node


def _fan_out(state: _State) -> list[Send] | str:
    sends = [
        Send("link", _Task(call=call, index=index, run_id=state["run_id"]))
        for index, call in enumerate(state["calls"])
    ]
    return sends or "assemble"


def _link_node(generator: RelationLinkGenerator, seconds: float) -> Any:
    async def node(task: _Task) -> _State:
        try:
            async with asyncio.timeout(seconds):
                drafts = await generator.link_relations(task["call"], task["run_id"])
            outcome = LinkOutcomeDto(drafts, None)
        except Exception as error:  # noqa: BLE001 — 호출 하나의 실패는 그 덩어리의 초안으로 멈추고 나머지는 계속 돕니다.
            outcome = LinkOutcomeDto(None, to_unit_failure(error))
        return {"outcomes": [(task["index"], outcome)]}

    return node


def _assemble_node(relations: RelationPolicy) -> Any:
    async def node(state: _State) -> _State:
        outcomes = tuple(o for _, o in sorted(state.get("outcomes", []), key=_index))
        refined = assemble_relations(
            state["inherited"],
            state["clusters"],
            state["calls"],
            outcomes,
            relations,
            ledger_failed=state["ledger_failed"],
        )
        return {"refined": refined}

    return node


def _index(item: tuple[int, LinkOutcomeDto]) -> int:
    return item[0]
