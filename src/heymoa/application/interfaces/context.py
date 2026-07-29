from abc import ABC, abstractmethod

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes

__all__ = ["ContextSource"]


class ContextSource(ABC):
    """대화의 근거를 당겨 옵니다.

    실패는 `ContextUnavailableError`로 좁혀서 던집니다.
    턴 안에서는 같은 자원을 다시 당기지 않고, 턴을 넘겨서는 캐시하지 않습니다.
    """

    @abstractmethod
    async def note(self, note_id: str) -> NoteSnapshot: ...

    @abstractmethod
    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        """이 목록에 없는 노트는 이 대화에서 읽을 수 없습니다."""
