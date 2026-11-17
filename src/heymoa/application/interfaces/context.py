import asyncio
from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.domain.entities.chat import ChatTurn

__all__ = ["ContextSource", "TurnContext"]


class ContextSource(ABC):
    """대화의 근거를 읽어 옵니다.

    실패는 `ContextUnavailableError` 로 올립니다. 턴 안에서는 같은 자원을 다시 읽지 않고, 턴을 넘겨
    캐시하지 않습니다.
    """

    @abstractmethod
    async def note(self, note_id: str) -> NoteSnapshotDto: ...

    @abstractmethod
    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        """저장된 요약만 읽습니다. 요약이 없으면 None 이고, 읽기 실패와 구분합니다."""

    @abstractmethod
    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        """저장된 화자 현황에서 이름이 없는 화자 수를 읽습니다."""

    @abstractmethod
    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        """지금 끝을 고정하고 마지막 `limit` 개 순번 구간의 전사를 읽습니다. 빈 순번은 채우지 않습니다."""

    @abstractmethod
    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        """이 대화가 읽을 수 있는 워크스페이스 노트 목록을 돌려줍니다. 목록에 없는 노트는 읽을 수 없습니다."""

    @abstractmethod
    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        """회의 하나의 명제와 판 이력 전부를 읽습니다. 실시간 lane 이 돌지 않은 회의는 비어 있습니다."""

    @abstractmethod
    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        """전사 좌표 `first`..`last` 의 확정 전사를 읽습니다. 없는 좌표는 건너뜁니다."""


class TurnContext(ABC):
    """턴 하나가 쓸 조회 창구를 엽니다."""

    @abstractmethod
    def session(self, reads: asyncio.Semaphore) -> AbstractAsyncContextManager[ContextSource]:
        """창구를 열고, 빠져나가면 이 턴이 시작한 조회를 전부 정리합니다.

        Args:
            reads: 이 턴의 읽기 동시 상한입니다. 읽기마다 한 자리를 쥡니다.
        """
