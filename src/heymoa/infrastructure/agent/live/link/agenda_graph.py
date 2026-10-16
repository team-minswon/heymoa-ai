"""회의 중 안건 thread 의 그래프입니다(APP-924).

    START → settle → hold ─┬─ 담당 그대로 ─┬─ 확정 있음 → apply → advance → END
                           │                └─ 빈 결과 → advance → END
                           └─ 잃음 → END (커서 그대로, 담당을 가진 쪽이 다시)

빈 결과도 담당을 확인한 뒤 전진합니다. 넘겨받은 쪽의 전진을 덮어쓰지 않으려는 것입니다.

상태에는 이번 구간 끝(묶음 수·워터마크)과 적용 전 확정만 둡니다. 명제·발화 본문은 노드 안에서 정본을
읽습니다. 확정은 기본 타입으로 바꿔 둡니다 — 저장기가 모르는 타입은 되읽을 때 dict 로 떨어집니다.
"""

from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.agendas import AgendaDto, DueNoteDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.live_link.agenda_link import AgendaLinkSteps

__all__ = ["AgendaLinkState", "build_agenda_graph", "owner_of"]


class AgendaLinkState(TypedDict, total=False):
    note_id: str
    batches: int
    """이번 구간 끝의 처리된 묶음 수입니다. 커서가 여기로 옮겨 갑니다."""
    watermark: int
    """이번 구간 끝의 발화 sequence 입니다."""
    ended: bool
    """회의 끝 마무리 실행입니다. 확정 입력이 전사 전체로 바뀝니다."""
    answer: dict[str, Any] | None
    """적용 전 확정입니다. 커서가 전진하면 비웁니다."""
    held: bool
    lost_claim: bool
    """적용 직전에 담당을 잃었습니다."""
    applied: bool
    consumed: str | None
    """이번 구간에서 소비한 실패의 오류 종류입니다."""


def build_agenda_graph(steps: AgendaLinkSteps, checkpointer: BaseCheckpointSaver[Any]) -> Any:
    graph = StateGraph(AgendaLinkState)
    graph.add_node("settle", _settle_node(steps))
    graph.add_node("hold", _hold_node(steps))
    graph.add_node("apply", _apply_node(steps))
    graph.add_node("advance", _advance_node(steps))
    graph.add_edge(START, "settle")
    graph.add_edge("settle", "hold")
    graph.add_conditional_edges("hold", _after_hold, ["apply", "advance", END])
    graph.add_edge("apply", "advance")
    graph.add_edge("advance", END)
    return graph.compile(checkpointer=checkpointer)


def owner_of(config: RunnableConfig) -> Tsid:
    """이번 실행을 돌리는 담당입니다. 밀린 실행을 넘겨받은 쪽은 자기 담당으로 적용합니다."""
    return parse_tsid(config["configurable"]["owner"])


def _settle_node(steps: AgendaLinkSteps) -> Any:
    async def node(state: AgendaLinkState) -> AgendaLinkState:
        note = DueNoteDto(
            _note_id(state), state["batches"], state["watermark"], ended=state.get("ended", False)
        )
        step = await steps.settle(note)
        answer = None if step.agendas is None else _to_state(step.agendas)
        return {"answer": answer, "consumed": step.consumed}

    return node


def _hold_node(steps: AgendaLinkSteps) -> Any:
    async def node(state: AgendaLinkState, config: RunnableConfig) -> AgendaLinkState:
        held = await steps.hold_claim(_note_id(state), owner_of(config))
        return {"held": held, "lost_claim": not held}

    return node


def _apply_node(steps: AgendaLinkSteps) -> Any:
    async def node(state: AgendaLinkState) -> AgendaLinkState:
        answer = state.get("answer")
        if answer is None:
            return {"applied": False}
        step = await steps.apply(_note_id(state), _from_state(answer))
        return {"applied": step.applied, "consumed": step.consumed or state.get("consumed")}

    return node


def _advance_node(steps: AgendaLinkSteps) -> Any:
    async def node(state: AgendaLinkState) -> AgendaLinkState:
        await steps.advance(_note_id(state), state["batches"])
        return {"answer": None}

    return node


def _after_hold(state: AgendaLinkState) -> str:
    if not state.get("held"):
        return END
    return "advance" if state.get("answer") is None else "apply"


def _note_id(state: AgendaLinkState) -> Tsid:
    return parse_tsid(state["note_id"])


def _to_state(agendas: NoteAgendasDto) -> dict[str, Any]:
    return {
        "as_of_sequence": agendas.as_of_sequence,
        "agendas": [
            {
                "agenda_id": None if a.agenda_id is None else str(a.agenda_id),
                "ref": a.ref,
                "title": a.title,
                "completed": a.completed,
                "proposal_ids": [str(p) for p in a.proposal_ids],
            }
            for a in agendas.agendas
        ],
    }


def _from_state(raw: dict[str, Any]) -> NoteAgendasDto:
    return NoteAgendasDto(
        raw["as_of_sequence"],
        tuple(
            AgendaDto(
                None if a["agenda_id"] is None else parse_tsid(a["agenda_id"]),
                a["ref"],
                a["title"],
                a["completed"],
                tuple(parse_tsid(p) for p in a["proposal_ids"]),
            )
            for a in raw["agendas"]
        ),
    )
