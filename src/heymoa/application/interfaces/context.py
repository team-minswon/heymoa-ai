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
    """대화의 근거를 당겨 옵니다.

    실패는 `ContextUnavailableError`로 좁혀서 던집니다.
    턴 안에서는 같은 자원을 다시 당기지 않고, 턴을 넘겨서는 캐시하지 않습니다.
    """

    @abstractmethod
    async def note(self, note_id: str) -> NoteSnapshotDto: ...

    @abstractmethod
    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        """저장된 요약만 읽습니다. 전사는 적재하지 않고 요약 부재와 읽기 실패를 구분합니다."""

    @abstractmethod
    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        """전사 대신 저장된 화자 현황에서 미지정 화자 수를 읽습니다."""

    @abstractmethod
    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        """현재 끝을 고정하고 마지막 limit개 순번 구간만 읽습니다. 순번 공백은 채우지 않습니다."""

    @abstractmethod
    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        """이 목록에 없는 노트는 이 대화에서 읽을 수 없습니다."""

    @abstractmethod
    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        """회의 하나의 명제와 판 이력 전부입니다. 실시간 lane 이 안 돈 회의는 비어 있습니다."""

    @abstractmethod
    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        """전사 좌표 `first`..`last` 의 확정 전사입니다. 없는 좌표는 건너뜁니다."""


class TurnContext(ABC):
    """턴 하나가 쓸 조회 창구를 엽니다.

    조회를 언제 정리하느냐가 이 인터페이스의 전부입니다. 부르는 쪽이 창구를 직접
    만들면 그 뒷정리까지 떠안고, 창구 구현이 바뀔 때 같이 바뀝니다.
    """

    @abstractmethod
    def session(self, reads: asyncio.Semaphore) -> AbstractAsyncContextManager[ContextSource]:
        """빠져나가면 이 턴이 시작한 조회를 전부 정리합니다. 턴을 넘겨 사는 것은 없습니다.

        `reads` 는 이 턴의 읽기 동시 상한입니다. 창구의 읽기마다 한 자리를 쥡니다.
        """
