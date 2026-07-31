from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes

__all__ = ["ContextSource", "TurnContext"]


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


class TurnContext(ABC):
    """턴 하나가 쓸 조회 창구를 엽니다.

    조회를 언제 정리하느냐가 이 인터페이스의 전부입니다. 부르는 쪽이 창구를 직접
    만들면 그 뒷정리까지 떠안고, 창구 구현이 바뀔 때 같이 바뀝니다.
    """

    @abstractmethod
    def session(self) -> AbstractAsyncContextManager[ContextSource]:
        """빠져나가면 이 턴이 시작한 조회를 전부 정리합니다. 턴을 넘겨 사는 것은 없습니다."""
