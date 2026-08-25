"""그 노트를 통째로 근거로 씁니다. 근거가 눈앞에 다 있는 즉답용입니다."""

from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["WholeNote"]


class WholeNote(Retriever):
    async def block(self, context: AgentContext) -> str:
        note_id = context.turn.note_id
        if note_id is None:
            raise ValueError("노트 컨텍스트에 note_id가 없습니다")
        return notes.note(await context.sources.note(note_id))

    def excluded_note(self, turn: ChatTurn) -> str | None:
        """**이 노트는 검색에서 뺍니다.** 컨텍스트가 이미 전문을 들고 있습니다.

        도구 인자로 두면 모델이 뒤집을 수 있어서 runtime context로 갑니다.
        """
        return turn.note_id
