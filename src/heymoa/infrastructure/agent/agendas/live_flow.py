"""회의 중 안건 확정 그래프. 읽기 → 확정 → 쓰기·색인.

    START → read → settle → write → END

확정 규칙은 회의 뒤 요약 그래프와 같은 `settle_during_meeting`·`settle_after_meeting` 이 갖고, 이 그래프는 순서만
갖습니다. 색인 실패는 안건 쓰기를 막지 않습니다.
"""

import logging
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from heymoa.application.dto.agendas import DueNoteDto, NoteAgendasDto, SettleProposalDto
from heymoa.application.interfaces.agendas import (
    AgendaIndex,
    AgendaSettleFlow,
    AgendaSettler,
    NoteAgendas,
)
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.services.agendas.live_inputs import TranscriptTexts, load_live_proposals
from heymoa.application.services.agendas.settle import settle_during_meeting
from heymoa.infrastructure.observability import Callbacks

__all__ = ["LangGraphAgendaSettleFlow"]

logger = logging.getLogger(__name__)


class _State(TypedDict, total=False):
    note: DueNoteDto
    prior: NoteAgendasDto
    proposals: tuple[SettleProposalDto, ...]
    settled: NoteAgendasDto | None
    saved: NoteAgendasDto | None


class LangGraphAgendaSettleFlow(AgendaSettleFlow):
    def __init__(
        self,
        agendas: NoteAgendas,
        runs: LiveRuns,
        texts: TranscriptTexts,
        settler: AgendaSettler,
        index: AgendaIndex,
        policy: AgendaSettlePolicy,
        callbacks: Callbacks = list,
    ) -> None:
        self._graph = _build_graph(agendas, runs, texts, settler, index, policy)
        self._callbacks = callbacks

    async def run_settle(self, note: DueNoteDto) -> NoteAgendasDto | None:
        config: RunnableConfig = {
            "callbacks": self._callbacks(),
            "run_name": "live-agendas",
            "metadata": {"note_id": str(note.note_id)},
        }
        state = await self._graph.ainvoke({"note": note}, config)
        saved: NoteAgendasDto | None = state.get("saved")
        return saved


def _build_graph(
    agendas: NoteAgendas,
    runs: LiveRuns,
    texts: TranscriptTexts,
    settler: AgendaSettler,
    index: AgendaIndex,
    policy: AgendaSettlePolicy,
) -> Any:
    async def read(state: _State) -> _State:
        note = state["note"]
        prior = await agendas.load_agendas(note.note_id)
        return {"prior": prior, "proposals": await load_live_proposals(runs, texts, note)}

    async def settle(state: _State) -> _State:
        note = state["note"]
        settled = await settle_during_meeting(
            state["prior"],
            state["proposals"],
            note.watermark_sequence,
            settler,
            policy,
            str(note.note_id),
        )
        return {"settled": settled}

    async def write(state: _State) -> _State:
        settled, note_id = state.get("settled"), state["note"].note_id
        if settled is None:
            return {"saved": None}
        saved = await agendas.save_agendas(note_id, settled)
        try:
            await index.save_titles(note_id, saved)
        except Exception as error:  # noqa: BLE001 — 색인 실패가 안건 쓰기를 되돌리지 않습니다
            logger.warning("안건 색인 실패: note_id=%s error=%s", note_id, type(error).__name__)
        return {"saved": saved}

    graph = StateGraph(_State)
    graph.add_node("read", read)
    graph.add_node("settle", settle)
    graph.add_node("write", write)
    graph.add_edge(START, "read")
    graph.add_edge("read", "settle")
    graph.add_edge("settle", "write")
    graph.add_edge("write", END)
    return graph.compile()
