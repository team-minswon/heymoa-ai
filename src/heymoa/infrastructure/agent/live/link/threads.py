"""회의마다 안건·관계 연결 thread 를 DB checkpoint 위에서 돌립니다(APP-924).

thread 하나에 실행은 하나씩만 이어집니다. 밀린 실행(`next` 가 비지 않음)이 있으면 새 입력 없이 이어
돌립니다 — 새 입력을 주면 LangGraph 가 밀린 실행을 버리고 새로 시작해, 실패한 적용이 조용히 사라집니다.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig

from heymoa.application.dto.agendas import DueNoteDto, LinkRunDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import LinkThreads
from heymoa.infrastructure.agent.live.link.agenda_graph import AgendaLinkState

__all__ = ["LangGraphLinkThreads"]


class LangGraphLinkThreads(LinkThreads):
    def __init__(self, agenda_graph: Any) -> None:
        """
        Args:
            agenda_graph: checkpointer 를 붙여 컴파일한 안건 그래프(`build_agenda_graph`).
        """
        self._agenda_graph = agenda_graph

    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        config: RunnableConfig = {
            "configurable": {"thread_id": f"{note.note_id}:agenda", "owner": str(owner)},
            "run_name": "live-link-agenda",
            "metadata": {"note_id": str(note.note_id)},
        }
        pending = bool((await self._agenda_graph.aget_state(config)).next)
        fresh: AgendaLinkState = {
            "note_id": str(note.note_id),
            "batches": note.processed_batches,
            "watermark": note.watermark_sequence,
            "held": False,
            "applied": False,
        }
        state = await self._agenda_graph.ainvoke(
            None if pending else fresh, config, durability="sync"
        )
        return LinkRunDto(resumed=pending, applied=bool(state.get("applied")))
