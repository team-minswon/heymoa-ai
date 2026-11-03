"""회의 안 판정과 회의 밖 검색·판정을 독립 그래프로 실행합니다."""

import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

import anyio
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingLinkJudge,
    MeetingModelBlockedError,
    TextEmbedder,
)
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.application.services.meeting_analysis.agenda.agenda_chains import (
    AgendaJudgment,
    chain_links,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_links import (
    AgendaLinkCall,
    agenda_judgments,
    agenda_link_calls,
    sketch_text,
    within_calls,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_points import (
    AgendaPoint,
    current_points,
    prior_points,
)
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["AgendaLinkGraph"]

type _Quietly = Callable[[Callable[[], Awaitable[Any]], str], Awaitable[Any]]


class _State(TypedDict, total=False):
    run_id: Tsid
    heres: tuple[AgendaPoint, ...]
    priors: tuple[AgendaPoint, ...]
    calls: tuple[AgendaLinkCall, ...]
    judgments: Annotated[list[AgendaJudgment], operator.add]


class _JudgeTask(TypedDict):
    run_id: Tsid
    call: AgendaLinkCall


class AgendaLinkGraph:
    def __init__(
        self,
        judge: MeetingLinkJudge,
        embedder: TextEmbedder,
        policy: MeetingLinksPolicy,
        max_concurrency: int,
        quietly: _Quietly,
    ) -> None:
        self._policy = policy
        self._max_concurrency = max_concurrency
        self._graph = _build(judge, embedder, policy, quietly)

    async def ainvoke(
        self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
    ) -> tuple[AgendaLinkDto, ...]:
        heres = current_points(agendas.segments, inputs, self._policy)
        if not heres:
            return ()
        priors = prior_points(inputs.prior_notes, self._policy)
        results: dict[str, list[AgendaJudgment]] = {}

        async def run(name: str, state: _State) -> None:
            result = await self._graph.ainvoke(state, self._config(run_id, name))
            results[name] = result.get("judgments", [])

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(
                    run,
                    "within",
                    _State(
                        run_id=run_id,
                        calls=within_calls(heres, self._policy),
                    ),
                )
                group.start_soon(run, "outside", _State(run_id=run_id, heres=heres, priors=priors))
        except BaseExceptionGroup as grouped:
            if grouped.subgroup(MeetingModelBlockedError) is not None:
                raise MeetingModelBlockedError("제공사가 안건 연결을 차단했습니다.") from None
            raise unwrap_error(grouped) from None
        return chain_links(heres, results["within"] + results["outside"])

    def _config(self, run_id: Tsid, scope: str) -> RunnableConfig:
        return {
            "run_name": f"agenda-links-{scope}",
            "metadata": {"run_key": str(run_id), "region": AnalysisRegion.SUMMARY.value},
            "max_concurrency": self._max_concurrency,
        }


def _build(
    judge: MeetingLinkJudge, embedder: TextEmbedder, policy: MeetingLinksPolicy, quietly: _Quietly
) -> Any:
    graph = StateGraph(_State)
    graph.add_node("shortlist", _shortlist_node(embedder, policy, quietly))
    graph.add_node("judge", _judge_node(judge, quietly), input_schema=_JudgeTask)
    graph.add_edge(START, "shortlist")
    graph.add_conditional_edges("shortlist", _fan_out, ["judge", END])
    graph.add_edge("judge", END)
    return graph.compile()


def _shortlist_node(embedder: TextEmbedder, policy: MeetingLinksPolicy, quietly: _Quietly) -> Any:
    async def retrieve(state: _State) -> tuple[AgendaLinkCall, ...]:
        heres, priors = state["heres"], state["priors"]
        if not priors:
            return ()
        texts = [sketch_text(point.sketch) for point in (*heres, *priors)]
        vectors = await embedder.embed_texts(texts)
        split = len(heres)
        return agenda_link_calls(heres, priors, vectors[:split], vectors[split:], policy)

    async def node(state: _State) -> _State:
        if "calls" in state:
            return {}
        calls = await quietly(lambda: retrieve(state), "agenda_embedding")
        return {"calls": calls or ()}

    return node


def _fan_out(state: _State) -> list[Send] | str:
    return [
        Send("judge", _JudgeTask(run_id=state["run_id"], call=call)) for call in state["calls"]
    ] or END


def _judge_node(judge: MeetingLinkJudge, quietly: _Quietly) -> Any:
    async def node(task: _JudgeTask) -> _State:
        call = task["call"]
        drafts = await quietly(
            lambda: judge.link_agendas(call.inputs, task["run_id"]), "agenda_link"
        )
        return {"judgments": list(agenda_judgments(call, drafts or ()))}

    return node
