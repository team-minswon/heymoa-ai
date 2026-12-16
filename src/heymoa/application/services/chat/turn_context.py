"""턴 하나 동안만 쓰는 조회 창구를 담습니다."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.chat.context import ContextSource, TurnContext
from heymoa.application.services.chat.turn_memo import TurnMemo
from heymoa.domain.entities.chat import ChatTurn

__all__ = ["TurnScopedContext", "TurnScopedContexts"]


class TurnScopedContexts(TurnContext):
    """턴마다 새 창구를 내주고 턴이 끝나면 닫습니다."""

    def __init__(self, source: ContextSource) -> None:
        self._source = source

    @asynccontextmanager
    async def session(self, reads: asyncio.Semaphore) -> AsyncGenerator[ContextSource]:
        scoped = TurnScopedContext(self._source, reads)
        try:
            yield scoped
        finally:
            await scoped.aclose()


class TurnScopedContext(ContextSource):
    """같은 자원은 한 턴에 한 번만 당기고, 턴이 끝나면 통째로 버립니다."""

    def __init__(self, source: ContextSource, reads: asyncio.Semaphore) -> None:
        self._source = source
        self._reads = reads
        """턴의 읽기 동시 상한입니다. 도구의 검색 읽기와 같은 자리를 나눠 씁니다."""
        self._notes = TurnMemo[str, NoteSnapshotDto]()
        self._summaries = TurnMemo[str, NoteSummaryDto | None]()
        self._speaker_counts = TurnMemo[str, int]()
        self._recent_lines = TurnMemo[tuple[str, int], tuple[SpokenLineDto, ...]]()
        self._workspaces = TurnMemo[str, WorkspaceNotesDto]()
        self._proposals = TurnMemo[str, NoteProposalsDto]()

    async def note(self, note_id: str) -> NoteSnapshotDto:
        return await self._notes.get(
            note_id, lambda: self._bounded(lambda: self._source.note(note_id))
        )

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        return await self._workspaces.get(
            workspace_id,
            lambda: self._bounded(lambda: self._source.workspace_notes(workspace_id)),
        )

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        return await self._summaries.get(
            note_id, lambda: self._bounded(lambda: self._source.read_summary(note_id, turn))
        )

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        return await self._speaker_counts.get(
            note_id,
            lambda: self._bounded(lambda: self._source.read_unnamed_speaker_count(note_id, turn)),
        )

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        return await self._recent_lines.get(
            (note_id, limit),
            lambda: self._bounded(lambda: self._source.read_recent_lines(note_id, turn, limit)),
        )

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        """같은 회의의 피드는 한 턴에 한 번만 읽고 명제를 찾습니다."""
        return await self._proposals.get(
            note_id, lambda: self._bounded(lambda: self._source.read_proposals(note_id))
        )

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        return await self._bounded(lambda: self._source.read_lines(note_id, first=first, last=last))

    async def _bounded[T](self, read: Callable[[], Awaitable[T]]) -> T:
        async with self._reads:
            return await read()

    async def aclose(self) -> None:
        """턴이 끝나면 남은 조회를 모두 취소해 거둔 뒤 기억을 한꺼번에 비웁니다.

        거두는 동안 들어온 조회는 취소된 결과를 받고 새로 읽지 않습니다.
        """
        memos = (
            self._notes,
            self._summaries,
            self._speaker_counts,
            self._recent_lines,
            self._workspaces,
            self._proposals,
        )
        pending = [load for memo in memos for load in memo.cancel()]
        await asyncio.gather(*pending, return_exceptions=True)
        for memo in memos:
            memo.clear()
