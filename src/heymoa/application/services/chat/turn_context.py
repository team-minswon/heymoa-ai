"""턴 하나 동안만 쓰는 조회 창구를 담습니다."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.context import ContextSource, TurnContext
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
        self._notes: dict[str, asyncio.Task[NoteSnapshotDto]] = {}
        self._summaries: dict[str, asyncio.Task[NoteSummaryDto | None]] = {}
        self._speaker_counts: dict[str, asyncio.Task[int]] = {}
        self._recent_lines: dict[tuple[str, int], asyncio.Task[tuple[SpokenLineDto, ...]]] = {}
        self._workspaces: dict[str, asyncio.Task[WorkspaceNotesDto]] = {}
        self._proposals: dict[str, asyncio.Task[NoteProposalsDto]] = {}

    async def note(self, note_id: str) -> NoteSnapshotDto:
        if note_id not in self._notes:
            self._notes[note_id] = asyncio.ensure_future(
                self._bounded(lambda: self._source.note(note_id))
            )
        return await asyncio.shield(self._notes[note_id])

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        if workspace_id not in self._workspaces:
            self._workspaces[workspace_id] = asyncio.ensure_future(
                self._bounded(lambda: self._source.workspace_notes(workspace_id))
            )
        return await asyncio.shield(self._workspaces[workspace_id])

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        if note_id not in self._summaries:
            self._summaries[note_id] = asyncio.ensure_future(
                self._bounded(lambda: self._source.read_summary(note_id, turn))
            )
        return await asyncio.shield(self._summaries[note_id])

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        if note_id not in self._speaker_counts:
            self._speaker_counts[note_id] = asyncio.ensure_future(
                self._bounded(lambda: self._source.read_unnamed_speaker_count(note_id, turn))
            )
        return await asyncio.shield(self._speaker_counts[note_id])

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        key = (note_id, limit)
        if key not in self._recent_lines:
            self._recent_lines[key] = asyncio.ensure_future(
                self._bounded(lambda: self._source.read_recent_lines(note_id, turn, limit))
            )
        return await asyncio.shield(self._recent_lines[key])

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        """같은 회의의 피드는 한 턴에 한 번만 읽고 명제를 찾습니다."""
        if note_id not in self._proposals:
            self._proposals[note_id] = asyncio.ensure_future(
                self._bounded(lambda: self._source.read_proposals(note_id))
            )
        return await asyncio.shield(self._proposals[note_id])

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        return await self._bounded(lambda: self._source.read_lines(note_id, first=first, last=last))

    async def _bounded[T](self, read: Callable[[], Awaitable[T]]) -> T:
        async with self._reads:
            return await read()

    async def aclose(self) -> None:
        """턴이 끝나면 남은 조회를 거둡니다."""
        pending: list[asyncio.Task[Any]] = [
            *self._notes.values(),
            *self._summaries.values(),
            *self._speaker_counts.values(),
            *self._recent_lines.values(),
            *self._workspaces.values(),
            *self._proposals.values(),
        ]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self._notes.clear()
        self._summaries.clear()
        self._speaker_counts.clear()
        self._recent_lines.clear()
        self._workspaces.clear()
        self._proposals.clear()
