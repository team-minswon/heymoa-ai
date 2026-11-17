"""회의마다 안건·관계 연결 thread 를 DB checkpoint 위에서 돌립니다."""

from typing import Any

from langchain_core.runnables import RunnableConfig

from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import LinkStepError, LinkThreads

__all__ = ["LangGraphLinkThreads"]

_AGENDA, _RELATION = "agenda", "relation"


class LangGraphLinkThreads(LinkThreads):
    def __init__(self, agenda_graph: Any, relation_graph: Any) -> None:
        """Args:
        agenda_graph: checkpointer 를 붙여 컴파일한 안건 그래프(`build_agenda_graph`)입니다.
        relation_graph: 같은 checkpointer 의 관계 그래프(`build_relation_graph`)입니다.
        """
        self._graphs = {_AGENDA: agenda_graph, _RELATION: relation_graph}

    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        return await self._run(_AGENDA, note, owner)

    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        return await self._run(_RELATION, note, owner)

    async def delete_threads(self, note_id: Tsid) -> None:
        for name, graph in self._graphs.items():
            await graph.checkpointer.adelete_thread(_thread_id(note_id, name))

    async def _run(self, name: str, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        graph = self._graphs[name]
        config: RunnableConfig = {
            "configurable": {"thread_id": _thread_id(note.note_id, name), "owner": str(owner)},
            "run_name": f"live-link-{name}",
            "metadata": {"note_id": str(note.note_id)},
        }
        snapshot = await graph.aget_state(config)
        pending = bool(snapshot.next)
        resumed_closing = bool(snapshot.values.get("ended"))
        fresh = {
            "note_id": str(note.note_id),
            "batches": note.processed_batches,
            "watermark": note.watermark_sequence,
            "ended": note.ended,
            "held": False,
            "lost_claim": False,
            "applied": False,
            "consumed": None,
        }
        try:
            state = await graph.ainvoke(None if pending else fresh, config, durability="sync")
            if pending and note.ended and not resumed_closing:
                state = await graph.ainvoke(fresh, config, durability="sync")
        except Exception as error:
            stuck = (await graph.aget_state(config)).next
            raise LinkStepError(stuck[0] if stuck else "unknown", error) from error
        return LinkRunDto(
            resumed=pending,
            applied=bool(state.get("applied")),
            lost_claim=bool(state.get("lost_claim")),
            consumed=state.get("consumed"),
        )


def _thread_id(note_id: Tsid, name: str) -> str:
    return f"{note_id}:{name}"
