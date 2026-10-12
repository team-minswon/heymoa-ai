"""회의 간 연결 그래프 둘. 명제 연결은 후보 → 검증, 안건 이어짐은 임베딩 → 판정이고 단계마다 호출을 함께 돌립니다.

    명제   START ─ Send × 후보 호출 → propose → gather ─ Send × 검증 묶음 → verify → END
    안건   START → shortlist ─ Send × 판정 묶음 → judge → END

무엇을 부르고 답을 어떻게 거를지는 application(`meeting_links`·`agenda_links`)이 정합니다. 호출 하나가 실패하면 그
호출의 연결만 빠지고 나머지는 계속 돕니다. 동시 실행 상한은 run config 의 `max_concurrency` 입니다.
"""

import logging
import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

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
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingLinkJudge, TextEmbedder
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.relations.agenda_links import (
    AgendaLinkCall,
    agenda_link_calls,
    agenda_links_from,
    here_agendas,
    prior_agendas,
    sketch_text,
)
from heymoa.application.services.meeting_analysis.relations.meeting_links import (
    candidate_calls,
    hypotheses_from,
    links_from,
    past_items,
    verify_batches,
)
from heymoa.infrastructure.observability import Callbacks

__all__ = ["LangGraphMeetingLinker"]

logger = logging.getLogger(__name__)

type _ReportFailure = Callable[[str], None]


class _LinkState(TypedDict, total=False):
    run_id: Tsid
    calls: tuple[LinkCandidateInputDto, ...]
    hypotheses: Annotated[list[LinkHypothesisDto], operator.add]
    links: Annotated[list[MeetingLinkDto], operator.add]


class _ProposeTask(TypedDict):
    run_id: Tsid
    call: LinkCandidateInputDto


class _VerifyTask(TypedDict):
    run_id: Tsid
    batch: LinkVerifyInputDto


class _AgendaState(TypedDict, total=False):
    run_id: Tsid
    inputs: MeetingInputDto
    agendas: Agendas
    calls: tuple[AgendaLinkCall, ...]
    links: Annotated[list[AgendaLinkDto], operator.add]


class _JudgeTask(TypedDict):
    run_id: Tsid
    call: AgendaLinkCall


class LangGraphMeetingLinker:
    def __init__(
        self,
        judge: MeetingLinkJudge,
        embedder: TextEmbedder,
        policy: MeetingLinksPolicy,
        max_concurrency: int,
        callbacks: Callbacks = list,
        report_failure: _ReportFailure = lambda _stage: None,
    ) -> None:
        self._policy = policy
        self._max_concurrency = max_concurrency
        self._callbacks = callbacks
        quietly = _quietly(report_failure)
        self._links = _build_link_graph(judge, policy, quietly)
        self._agendas = _build_agenda_graph(judge, embedder, policy, quietly)

    async def link_meetings(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> tuple[MeetingLinkDto, ...]:
        calls = candidate_calls(inputs, past_items(inputs.prior_notes, self._policy), self._policy)
        if not calls:
            return ()
        state = await self._links.ainvoke(
            {"run_id": run_id, "calls": calls}, self._config(run_id, "link-meetings")
        )
        return tuple(state.get("links", []))

    async def link_agendas(
        self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
    ) -> tuple[AgendaLinkDto, ...]:
        if not inputs.prior_notes or not agendas.segments:
            return ()
        state = await self._agendas.ainvoke(
            {"run_id": run_id, "inputs": inputs, "agendas": agendas},
            self._config(run_id, "link-agendas"),
        )
        return tuple(state.get("links", []))

    def _config(self, run_id: Tsid, name: str) -> RunnableConfig:
        return {
            "callbacks": self._callbacks(),
            "run_name": name,
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.RELATIONS.value},
            "max_concurrency": self._max_concurrency,
        }


def _build_link_graph(
    judge: MeetingLinkJudge, policy: MeetingLinksPolicy, quietly: "_Quietly"
) -> Any:
    graph = StateGraph(_LinkState)
    graph.add_node("propose", _propose_node(judge, quietly), input_schema=_ProposeTask)
    graph.add_node("gather", _pass)
    graph.add_node("verify", _verify_node(judge, quietly), input_schema=_VerifyTask)
    graph.add_conditional_edges(START, _propose_fan_out, ["propose"])
    graph.add_edge("propose", "gather")
    graph.add_conditional_edges("gather", _verify_fan_out(policy), ["verify", END])
    graph.add_edge("verify", END)
    return graph.compile()


def _build_agenda_graph(
    judge: MeetingLinkJudge, embedder: TextEmbedder, policy: MeetingLinksPolicy, quietly: "_Quietly"
) -> Any:
    graph = StateGraph(_AgendaState)
    graph.add_node("shortlist", _shortlist_node(embedder, policy, quietly))
    graph.add_node("judge", _judge_node(judge, quietly), input_schema=_JudgeTask)
    graph.add_edge(START, "shortlist")
    graph.add_conditional_edges("shortlist", _judge_fan_out, ["judge", END])
    graph.add_edge("judge", END)
    return graph.compile()


def _pass(state: _LinkState) -> _LinkState:
    """후보 호출이 다 끝난 것을 기다리는 자리입니다."""
    return {}


def _propose_fan_out(state: _LinkState) -> list[Send]:
    return [Send("propose", _ProposeTask(run_id=state["run_id"], call=c)) for c in state["calls"]]


def _propose_node(judge: MeetingLinkJudge, quietly: "_Quietly") -> Any:
    async def node(task: _ProposeTask) -> _LinkState:
        call = task["call"]
        drafts = await quietly(lambda: judge.propose_links(call, task["run_id"]), "link_candidate")
        return {"hypotheses": list(hypotheses_from(call, drafts or ()))}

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
        return {"links": list(links_from(batch, answers or ()))}

    return node


def _shortlist_node(embedder: TextEmbedder, policy: MeetingLinksPolicy, quietly: "_Quietly") -> Any:
    """이번 안건과 앞선 안건을 임베딩해 판정 묶음을 만듭니다. 임베딩이 실패하면 안건 이어짐 없이 끝납니다."""

    async def node(state: _AgendaState) -> _AgendaState:
        heres = here_agendas(state["agendas"].segments, state["inputs"], policy)
        priors = prior_agendas(state["inputs"].prior_notes, policy)
        if not heres or not priors:
            return {"calls": ()}
        texts = [sketch_text(a.sketch) for a in heres] + [sketch_text(a.sketch) for a in priors]
        vectors = await quietly(lambda: embedder.embed_texts(texts), "agenda_embedding")
        if vectors is None:
            return {"calls": ()}
        split = len(heres)
        return {"calls": agenda_link_calls(heres, priors, vectors[:split], vectors[split:], policy)}

    return node


def _judge_fan_out(state: _AgendaState) -> list[Send] | str:
    sends = [Send("judge", _JudgeTask(run_id=state["run_id"], call=c)) for c in state["calls"]]
    return sends or END


def _judge_node(judge: MeetingLinkJudge, quietly: "_Quietly") -> Any:
    async def node(task: _JudgeTask) -> _AgendaState:
        call = task["call"]
        drafts = await quietly(
            lambda: judge.link_agendas(call.inputs, task["run_id"]), "agenda_link"
        )
        return {"links": list(agenda_links_from(call, drafts or ()))}

    return node


type _Quietly = Callable[[Callable[[], Awaitable[Any]], str], Awaitable[Any]]


def _quietly(report_failure: _ReportFailure) -> _Quietly:
    """호출 하나의 실패를 그 호출의 결과 없음으로 바꾸고 셉니다. 취소는 그대로 올립니다."""

    async def run(call: Callable[[], Awaitable[Any]], stage: str) -> Any:
        try:
            return await call()
        except Exception as error:  # noqa: BLE001 — 호출 하나가 실패해도 나머지 연결은 냅니다.
            logger.warning(
                "회의 간 연결 호출 실패: stage=%s exception_type=%s", stage, type(error).__name__
            )
            report_failure(stage)
            return None

    return run
