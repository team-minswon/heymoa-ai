"""노트 목록만 근거로 씁니다. 본문은 도구가 필요할 때 읽습니다."""

from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["NoteIndex"]


class NoteIndex(Retriever):
    async def block(self, context: AgentContext) -> str:
        found = await context.sources.workspace_notes(context.turn.workspace_id)
        return notes.index(found)

    def excluded_note(self, turn: ChatTurn) -> str | None:
        """뺄 것이 없습니다. 목록만 들고 있어서 검색이 주력입니다."""
        return None
