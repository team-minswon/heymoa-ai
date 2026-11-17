"""회의 중 관계 thread 의 그래프입니다.

START → link → hold ─┬─ 담당 그대로 ─┬─ 쓸 것 있음 → apply → advance → END
                     │                └─ 쓸 것 없음 → advance → END
                     └─ 잃음 → END (커서 그대로)
"""

from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.agendas import DueNoteDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid
from heymoa.application.services.live_link.relation_link import RelationLinkDto, RelationLinkSteps
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import EndpointChange, RelationEdgeVo
from heymoa.infrastructure.agent.live.link.agenda_graph import owner_of

__all__ = ["RelationLinkState", "build_relation_graph"]


class RelationLinkState(TypedDict, total=False):
    note_id: str
    batches: int
    watermark: int
    ended: bool
    """회의 끝 마무리 실행인지입니다. 이어 돈 실행이 마무리였으면 다시 열지 않습니다."""
    cycle_key: str
    link: dict[str, Any] | None
    """적용 전 호출 결과입니다. 커서가 전진하면 비웁니다."""
    held: bool
    lost_claim: bool
    applied: bool
    consumed: str | None


def build_relation_graph(steps: RelationLinkSteps, checkpointer: BaseCheckpointSaver[Any]) -> Any:
    graph = StateGraph(RelationLinkState)
    graph.add_node("link", _link_node(steps))
    graph.add_node("hold", _hold_node(steps))
    graph.add_node("apply", _apply_node(steps))
    graph.add_node("advance", _advance_node(steps))
    graph.add_edge(START, "link")
    graph.add_edge("link", "hold")
    graph.add_conditional_edges("hold", _after_hold, ["apply", "advance", END])
    graph.add_edge("apply", "advance")
    graph.add_edge("advance", END)
    return graph.compile(checkpointer=checkpointer)


def _link_node(steps: RelationLinkSteps) -> Any:
    async def node(state: RelationLinkState) -> RelationLinkState:
        link = await steps.link(_note(state))
        return {"link": _to_state(link), "cycle_key": str(new_tsid()), "consumed": link.consumed}

    return node


def _hold_node(steps: RelationLinkSteps) -> Any:
    async def node(state: RelationLinkState, config: RunnableConfig) -> RelationLinkState:
        held = await steps.hold_claim(_note_id(state), owner_of(config))
        return {"held": held, "lost_claim": not held}

    return node


def _apply_node(steps: RelationLinkSteps) -> Any:
    async def node(state: RelationLinkState) -> RelationLinkState:
        step = await steps.apply(
            _note(state), _from_state(state.get("link")), parse_tsid(state["cycle_key"])
        )
        return {"applied": step.applied, "consumed": step.consumed or state.get("consumed")}

    return node


def _advance_node(steps: RelationLinkSteps) -> Any:
    async def node(state: RelationLinkState) -> RelationLinkState:
        await steps.advance(
            _note_id(state),
            state["batches"],
            _from_state(state.get("link")),
            parse_tsid(state["cycle_key"]),
        )
        return {"link": None}

    return node


def _after_hold(state: RelationLinkState) -> str:
    """담당이 그대로면 쓸 것이 있을 때 적용으로, 없으면 전진으로 보냅니다."""
    if not state.get("held"):
        return END
    return "apply" if _from_state(state.get("link")).has_events() else "advance"


def _note(state: RelationLinkState) -> DueNoteDto:
    return DueNoteDto(_note_id(state), state["batches"], state["watermark"])


def _note_id(state: RelationLinkState) -> Tsid:
    return parse_tsid(state["note_id"])


def _to_state(link: RelationLinkDto) -> dict[str, Any]:
    return {
        "new": [str(p) for p in link.new],
        "edges": [[e.source, e.target, e.kind] for e in link.edges],
        "changes": [[c.proposition, str(c.change), str(c.kind), c.revision] for c in link.changes],
    }


def _from_state(raw: dict[str, Any] | None) -> RelationLinkDto:
    if raw is None:
        return RelationLinkDto((), (), ())
    return RelationLinkDto(
        tuple(parse_tsid(p) for p in raw["new"]),
        tuple(_edge_from_state(edge) for edge in raw["edges"]),
        tuple(
            EndpointChangeDto(p, EndpointChange(c), ProposalKind(k), int(r))
            for p, c, k, r in raw["changes"]
        ),
    )


def _edge_from_state(raw: list[str]) -> RelationEdgeVo:
    """상태에서 적용 대기 구간을 읽습니다. 이유 전용 형식도 읽습니다."""
    if len(raw) == 2:
        return RelationEdgeVo(raw[0], raw[1], "SUPPORTS")
    source, target, kind = raw
    return RelationEdgeVo(source, target, kind)
