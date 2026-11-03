"""명제 연결과 안건 사슬 그래프를 조립합니다.

이전 회의와 승격 항목이 같은 후보·검증 그래프를 공유하므로 한 곳에서 조립합니다.
"""

import logging
import math
import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

import anyio
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDto,
    LinkCandidateInputDto,
    LinkHypothesisDto,
    LinkVerifyInputDto,
    MeetingLinkDto,
)
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingLinkJudge,
    MeetingModelBlockedError,
    TextEmbedder,
)
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    approved_candidate_calls,
    candidate_calls,
    candidate_sources,
    hypotheses_from,
    links_from,
    past_items,
    verify_batches,
)
from heymoa.application.services.task_groups import unwrap_error
from heymoa.infrastructure.agent.analysis.agenda_link_graph import AgendaLinkGraph
from heymoa.infrastructure.agent.analysis.relation_pair_graph import RelationPairGraph
from heymoa.infrastructure.llm.failures import FailureKind, translate

__all__ = ["LangGraphMeetingLinker"]

logger = logging.getLogger(__name__)

type _ReportFailure = Callable[[str], None]


class _LinkState(TypedDict, total=False):
    run_id: Tsid
    inputs: MeetingInputDto
    calls: tuple[LinkCandidateInputDto, ...]
    hypotheses: Annotated[list[LinkHypothesisDto], operator.add]
    links: Annotated[list[MeetingLinkDto], operator.add]
    completed: Annotated[int, operator.add]
    failed: Annotated[int, operator.add]
    checked: Annotated[int, operator.add]


class _ProposeTask(TypedDict):
    run_id: Tsid
    call: LinkCandidateInputDto


class _VerifyTask(TypedDict):
    run_id: Tsid
    batch: LinkVerifyInputDto


class LangGraphMeetingLinker:
    def __init__(
        self,
        judge: MeetingLinkJudge,
        embedder: TextEmbedder,
        policy: MeetingLinksPolicy,
        max_concurrency: int,
        report_failure: _ReportFailure = lambda _stage: None,
    ) -> None:
        self._policy = policy
        self._max_concurrency = max_concurrency
        quietly = _quietly(report_failure)
        self._links = _build_link_graph(judge, embedder, policy, quietly, report_failure)
        self._pairs = RelationPairGraph(judge, policy, max_concurrency, quietly)
        self._agendas = AgendaLinkGraph(judge, embedder, policy, max_concurrency, quietly)

    async def analyze_meetings(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        results: dict[str, RelationCallResultDto] = {}

        async def run(name: str, work: Callable[[], Awaitable[RelationCallResultDto]]) -> None:
            results[name] = await work()

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(run, "within", lambda: self._pairs.ainvoke(inputs, run_id))
                group.start_soon(run, "prior", lambda: self._link_prior(inputs, run_id))
        except BaseExceptionGroup as grouped:
            if grouped.subgroup(MeetingModelBlockedError) is not None:
                raise MeetingModelBlockedError("제공사가 회의 연결을 차단했습니다.") from None
            raise unwrap_error(grouped) from None
        within, prior = results["within"], results["prior"]
        return RelationCallResultDto(
            within.links + prior.links,
            within.completed + prior.completed,
            within.failed + prior.failed,
            within.checked + prior.checked,
        )

    async def _link_prior(self, inputs: MeetingInputDto, run_id: Tsid) -> RelationCallResultDto:
        state = await self._links.ainvoke(
            {"run_id": run_id, "inputs": inputs}, self._config(run_id, "link-meetings")
        )
        return _call_result(state)

    async def analyze_projects(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        calls = approved_candidate_calls(inputs, self._policy)
        if not calls:
            return RelationCallResultDto()
        state = await self._links.ainvoke(
            {"run_id": run_id, "calls": calls}, self._config(run_id, "link-approved-items")
        )
        return _call_result(state)

    async def link_agendas(
        self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
    ) -> tuple[AgendaLinkDto, ...]:
        return await self._agendas.ainvoke(inputs, agendas, run_id)

    def _config(self, run_id: Tsid, name: str) -> RunnableConfig:
        return {
            "run_name": name,
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.RELATIONS.value},
            "max_concurrency": self._max_concurrency,
        }


def _build_link_graph(
    judge: MeetingLinkJudge,
    embedder: TextEmbedder,
    policy: MeetingLinksPolicy,
    quietly: "_Quietly",
    report_failure: _ReportFailure,
) -> Any:
    graph = StateGraph(_LinkState)
    graph.add_node("shortlist", _shortlist_node(embedder, policy, quietly, report_failure))
    graph.add_node("propose", _propose_node(judge, quietly), input_schema=_ProposeTask)
    graph.add_node("gather", _pass)
    graph.add_node("verify", _verify_node(judge, quietly), input_schema=_VerifyTask)
    graph.add_edge(START, "shortlist")
    graph.add_conditional_edges("shortlist", _propose_fan_out, ["propose", END])
    graph.add_edge("propose", "gather")
    graph.add_conditional_edges("gather", _verify_fan_out(policy), ["verify", END])
    graph.add_edge("verify", END)
    return graph.compile()


def _pass(state: _LinkState) -> _LinkState:
    """후보 호출이 다 끝난 것을 기다리는 자리입니다."""
    return {}


def _propose_fan_out(state: _LinkState) -> list[Send] | str:
    return [
        Send("propose", _ProposeTask(run_id=state["run_id"], call=c)) for c in state["calls"]
    ] or END


def _shortlist_node(
    embedder: TextEmbedder,
    policy: MeetingLinksPolicy,
    quietly: "_Quietly",
    report_failure: _ReportFailure,
) -> Any:
    async def node(state: _LinkState) -> _LinkState:
        if "calls" in state:
            return {}
        inputs = state["inputs"]
        past = past_items(inputs.prior_notes, policy)
        sources = candidate_sources(inputs, policy)
        if not past or not sources:
            return {"calls": ()}
        texts = tuple(
            dict.fromkeys([item.content for item in sources] + [item.content for item in past])
        )
        embedded = await quietly(lambda: embedder.embed_texts(texts), "link_embedding")
        vectors = _embedding_map(texts, embedded, report_failure) if embedded is not None else {}
        complete = len(vectors) == len(texts) and len({len(v) for v in vectors.values()}) == 1
        return {
            "calls": candidate_calls(inputs, past, policy, vectors),
            "failed": int(not complete),
        }

    return node


def _embedding_map(
    texts: tuple[str, ...],
    vectors: tuple[tuple[float, ...], ...],
    report_failure: _ReportFailure,
) -> dict[str, tuple[float, ...]]:
    valid = {}
    for index, text in enumerate(texts):
        vector = vectors[index] if index < len(vectors) else ()
        if vector and all(math.isfinite(value) for value in vector) and math.hypot(*vector):
            valid[text] = vector
        else:
            report_failure("link_embedding_invalid")
    if len(vectors) > len(texts) or len({len(vector) for vector in valid.values()}) > 1:
        report_failure("link_embedding_invalid")
    return valid


def _propose_node(judge: MeetingLinkJudge, quietly: "_Quietly") -> Any:
    async def node(task: _ProposeTask) -> _LinkState:
        call = task["call"]
        drafts = await quietly(lambda: judge.propose_links(call, task["run_id"]), "link_candidate")
        hypotheses = hypotheses_from(call, drafts or ())
        return {
            "hypotheses": list(hypotheses),
            "completed": int(drafts is not None),
            "failed": int(drafts is None),
            "checked": int(drafts is not None and not hypotheses),
        }

    return node


def _verify_fan_out(policy: MeetingLinksPolicy) -> Callable[[_LinkState], list[Send] | str]:
    def route(state: _LinkState) -> list[Send] | str:
        batches = verify_batches(state.get("hypotheses", []), policy)
        sends = [Send("verify", _VerifyTask(run_id=state["run_id"], batch=b)) for b in batches]
        return sends or END

    return route


def _verify_node(judge: MeetingLinkJudge, quietly: "_Quietly") -> Any:
    async def node(task: _VerifyTask) -> _LinkState:
        batch = task["batch"]
        answers = await quietly(lambda: judge.verify_links(batch, task["run_id"]), "link_verify")
        return {
            "links": list(links_from(batch, answers or ())),
            "completed": int(answers is not None),
            "failed": int(answers is None),
            "checked": int(answers is not None),
        }

    return node


type _Quietly = Callable[[Callable[[], Awaitable[Any]], str], Awaitable[Any]]


def _call_result(state: _LinkState) -> RelationCallResultDto:
    return RelationCallResultDto(
        tuple(state.get("links", [])),
        state.get("completed", 0),
        state.get("failed", 0),
        state.get("checked", 0),
    )


def _quietly(report_failure: _ReportFailure) -> _Quietly:
    """호출 하나의 실패를 그 호출의 결과 없음으로 바꾸고 셉니다. 취소는 그대로 올립니다."""

    async def run(call: Callable[[], Awaitable[Any]], stage: str) -> Any:
        try:
            return await call()
        except MeetingModelBlockedError:
            raise
        except Exception as error:  # noqa: BLE001 — 호출 하나가 실패해도 나머지 연결은 냅니다.
            if translate(error).kind is FailureKind.MODERATION_BLOCKED:
                logger.error("회의 연결 제공사 차단: stage=%s error_type=MODERATION_BLOCKED", stage)
                raise MeetingModelBlockedError("제공사가 회의 연결을 차단했습니다.") from None
            report_failure(stage)
            return None

    return run
