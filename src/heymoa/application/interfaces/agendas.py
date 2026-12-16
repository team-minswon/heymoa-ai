from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.agendas import (
    DueNoteDto,
    LinkRunDto,
    NoteAgendasDto,
    SettleAnswerDto,
    SettleRequestDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.search import NoteScopeVo

__all__ = [
    "AgendaIndex",
    "AgendaReader",
    "AgendaSettler",
    "FoundAgendaDto",
    "LinkQueue",
    "LinkStepError",
    "LinkThreads",
    "NoteAgendas",
    "NoteAgendasError",
    "NoteAgendasRejectedError",
    "NoteMeetingEndedError",
]


class NoteMeetingEndedError(Exception):
    """회의가 끝난 노트에 회의 중 확정을 쓰려 했습니다."""


class AgendaSettler(Protocol):
    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        """안건을 확정합니다. 일시 장애는 정해진 횟수 안에서 다시 부릅니다.

        마지막 시도까지 장애였거나 그 밖의 실패면 예외를 올립니다.

        Returns:
            빈 답이 그 횟수만큼 이어지면 None 입니다. 안건은 비고 소속은 있는 답(「안건 없음」)은 정상
            답입니다.
        """
        ...


class NoteAgendas(Protocol):
    """server 의 노트 안건 행을 읽고 씁니다."""

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto: ...

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        """안건 행을 통째로 바꾸고 server 가 id 를 매긴 결과를 돌려줍니다.

        Raises:
            NoteMeetingEndedError: 회의가 끝난 노트입니다.
        """
        ...


class AgendaIndex(ABC):
    """안건 제목 검색 색인에 씁니다."""

    @abstractmethod
    async def save_titles(self, note_id: Tsid, agendas: NoteAgendasDto) -> None:
        """노트의 안건 제목을 색인에 맞춥니다. 바뀐 제목만 임베딩하고 사라진 안건은 지웁니다.

        임베딩이 실패하면 벡터 없이 제목만 남기고, 다음 쓰기가 그 행을 다시 임베딩합니다.
        """


@dataclass(frozen=True, slots=True)
class FoundAgendaDto:
    note_id: str
    agenda_id: str
    title: str


class AgendaReader(ABC):
    """회의 안건을 제목의 뜻으로 찾습니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundAgendaDto]:
        """범위 안의 안건을 가까운 순으로 돌려줍니다. 맞는 안건이 없으면 빈 목록입니다.

        Raises:
            SearchUnavailableError: 검색어 임베딩을 만들지 못했을 때입니다.
        """


class LinkQueue(ABC):
    """회의 중 연결(안건·관계)을 기다리는 회의와 그 담당을 다룹니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def find_due_notes(
        self, agenda_every: int, relation_every: int | None, limit: int
    ) -> tuple[DueNoteDto, ...]:
        """열린 명제가 모두 임베딩된 회의 가운데 연결할 차례인 회의를 돌려줍니다.

        진행 중인 회의는 안건이나 관계 커서 뒤로 처리한 묶음이 주기 이상 쌓인 회의이고, 끝난 회의는
        마지막 묶음까지 처리·색인했지만 아직 마무리하지 않은 회의입니다.

        Args:
            agenda_every: 안건을 연결할 주기(묶음 수)입니다.
            relation_every: 관계를 연결할 주기입니다. None 이면 관계는 보지 않습니다.
        """

    @abstractmethod
    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        """담당이 비었거나 기한이 지났으면 `owner` 가 맡고 True 를 돌려줍니다."""

    @abstractmethod
    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        """`owner` 가 아직 담당이면 기한을 지금부터 `seconds` 초로 늘리고 True 를 돌려줍니다."""

    @abstractmethod
    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None: ...

    @abstractmethod
    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
        """회의의 확정이 `batches` 묶음까지 반영했다고 적습니다. 빈 답으로 끝난 확정도 적습니다."""

    @abstractmethod
    async def mark_closed(self, note_id: Tsid) -> None:
        """회의 끝 마무리를 마쳤다고 적습니다. 그 회의는 다시 고르지 않습니다."""


class LinkThreads(ABC):
    """회의마다 안건·관계를 잇는 thread 를 돌립니다. 밀린 실행이 있으면 새 구간보다 먼저 이어 돌립니다."""

    @abstractmethod
    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        """안건 thread 를 한 번 돌립니다. 다시 하면 달라질 실패는 올리고, 그 실행은 밀린 채 남깁니다."""

    @abstractmethod
    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        """관계 thread 를 한 번 돌립니다. 실패 처리는 `run_agendas` 와 같습니다."""

    @abstractmethod
    async def delete_threads(self, note_id: Tsid) -> None:
        """회의의 두 thread 를 지웁니다. 회의 끝 마무리 뒤나 노트가 지워졌을 때 부릅니다."""


class LinkStepError(Exception):
    """연결 thread 의 한 걸음이 다시 할 실패로 끝났습니다."""

    def __init__(self, step: str, error: Exception) -> None:
        super().__init__(f"{step}: {type(error).__name__}")
        self.step = step
        """실패한 걸음(그래프 노드)의 이름입니다."""
        self.error_type = type(error).__name__


class NoteAgendasError(Exception):
    """server 안건 행을 읽거나 쓰지 못했습니다. 다음 확정에서 다시 할 수 있습니다."""


class NoteAgendasRejectedError(NoteAgendasError):
    """server 가 요청을 거절했습니다. 같은 요청을 다시 해도 결과가 같습니다."""
