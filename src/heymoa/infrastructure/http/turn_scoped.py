import asyncio

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes
from heymoa.application.interfaces.context import ContextSource

__all__ = ["TurnScopedContext"]


class TurnScopedContext(ContextSource):
    """한 턴짜리입니다. 같은 자원은 한 번만 당기고, 턴이 끝나면 통째로 버립니다.

    조립과 도구가 같은 것을 두세 번 당기지 않게 하고, 같은 경계를 보게 합니다.
    """

    def __init__(self, source: ContextSource) -> None:
        self._source = source
        self._notes: dict[str, asyncio.Task[NoteSnapshot]] = {}
        self._workspaces: dict[str, asyncio.Task[WorkspaceNotes]] = {}

    async def note(self, note_id: str) -> NoteSnapshot:
        # shield는 기다리던 한쪽이 취소돼도 나머지의 조회를 살리려는 것입니다.
        if note_id not in self._notes:
            self._notes[note_id] = asyncio.ensure_future(self._source.note(note_id))
        return await asyncio.shield(self._notes[note_id])

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        if workspace_id not in self._workspaces:
            self._workspaces[workspace_id] = asyncio.ensure_future(
                self._source.workspace_notes(workspace_id)
            )
        return await asyncio.shield(self._workspaces[workspace_id])

    async def aclose(self) -> None:
        """턴이 끝나면 부릅니다. 안 부르면 취소된 턴의 조회가 혼자 남아 계속 돕니다."""
        pending: list[asyncio.Task[NoteSnapshot] | asyncio.Task[WorkspaceNotes]] = [
            *self._notes.values(),
            *self._workspaces.values(),
        ]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self._notes.clear()
        self._workspaces.clear()
