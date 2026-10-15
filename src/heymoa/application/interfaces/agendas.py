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
    """회의가 끝난 노트에 회의 중 확정을 쓰려 했습니다. 회의 뒤 확정이 그 자리를 맡습니다."""


class AgendaSettler(Protocol):
    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        """안건을 확정합니다. 빈 답이 정해진 횟수만큼 이어지면 None 을 돌려줍니다.

        「안건 없음」(안건은 비고 소속은 있는 답)은 정상 답입니다. 일시 장애도 같은 횟수 안에서 다시
        부르고, 마지막 시도까지 장애였거나 그 밖의 실패면 올립니다.
        """
        ...


class NoteAgendas(Protocol):
    """server 의 노트 안건 행입니다."""

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto: ...

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        """행을 통째로 교체하고 server 가 id 를 매긴 결과를 돌려줍니다.

        Raises:
            NoteMeetingEndedError: 회의가 끝난 노트입니다.
        """
        ...


class AgendaIndex(ABC):
    """안건 제목 검색 색인입니다. 명제 색인과 따로 둡니다."""

    @abstractmethod
    async def save_titles(self, note_id: Tsid, agendas: NoteAgendasDto) -> None:
        """이 노트의 안건 제목을 색인에 맞춥니다. 바뀐 제목만 임베딩하고 사라진 안건은 지웁니다.

        임베딩이 실패하면 벡터 없이 제목만 남기고, 다음 쓰기가 벡터 없는 행을 다시 임베딩합니다.
        """


@dataclass(frozen=True, slots=True)
class FoundAgendaDto:
    note_id: str
    agenda_id: str
    title: str


class AgendaReader(ABC):
    """회의의 안건을 제목의 뜻으로 찾는 능력입니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundAgendaDto]:
        """범위 안의 안건을 가까운 순으로 돌려줍니다. 못 찾으면 `SearchUnavailableError` 입니다."""


class LinkQueue(ABC):
    """회의 중 연결(안건·관계)을 기다리는 회의와 그 담당입니다. 저장 실패는 `StorageError` 로 올립니다."""

    @abstractmethod
    async def find_due_notes(
        self, agenda_every: int, relation_every: int | None, limit: int
    ) -> tuple[DueNoteDto, ...]:
        """열린 명제가 모두 임베딩된 회의 중 연결할 차례인 것입니다. 임베딩 뒤에 연결해야 두 호출이 의미 축을 씁니다.

        진행 중이면 안건이나 관계 커서 뒤로 처리한 묶음이 그 주기 이상 쌓인 회의, end 가 찍혔으면 마지막 묶음까지
        처리·색인됐고 아직 마무리하지 않은 회의입니다. `relation_every` 가 None 이면 관계는 보지 않습니다."""

    @abstractmethod
    async def claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        """담당이 비었거나 지났으면 `owner` 가 잡고 참을 냅니다."""

    @abstractmethod
    async def extend_claim(self, note_id: Tsid, owner: Tsid, seconds: float) -> bool:
        """`owner` 가 아직 담당이면 기한을 지금부터 `seconds` 로 늘리고 참을 냅니다."""

    @abstractmethod
    async def unclaim(self, note_id: Tsid, owner: Tsid) -> None: ...

    @abstractmethod
    async def mark_settled_batches(self, note_id: Tsid, batches: int) -> None:
        """이 회의의 확정이 `batches` 묶음까지 반영했다고 남깁니다. 빈 답으로 끝난 확정도 남겨 매 tick 다시 부르지 않습니다."""

    @abstractmethod
    async def mark_closed(self, note_id: Tsid) -> None:
        """회의 끝 마무리를 마쳤다고 남깁니다. 다시 고르지 않습니다."""


class LinkThreads(ABC):
    """회의마다 안건·관계를 잇는 thread 입니다. 밀린 실행이 있으면 새 구간보다 그것을 먼저 이어 돌립니다."""

    @abstractmethod
    async def run_agendas(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        """안건 thread 를 한 번 돌립니다. 다시 하면 달라질 실패는 올리고, 그 실행은 밀린 채 남습니다."""

    @abstractmethod
    async def run_relations(self, note: DueNoteDto, owner: Tsid) -> LinkRunDto:
        """관계 thread 를 한 번 돌립니다. 실패 처리는 안건 thread 와 같습니다."""

    @abstractmethod
    async def delete_threads(self, note_id: Tsid) -> None:
        """회의의 두 thread 를 지웁니다. 회의 끝 마무리 뒤나 노트가 지워졌을 때입니다."""


class LinkStepError(Exception):
    """연결 thread 의 한 걸음이 다시 할 실패로 끝났습니다. thread 는 그 걸음에서 밀린 채 남습니다."""

    def __init__(self, step: str, error: Exception) -> None:
        super().__init__(f"{step}: {type(error).__name__}")
        self.step = step
        """실패한 걸음(그래프 노드) 이름입니다. 호출과 적용을 가릅니다."""
        self.error_type = type(error).__name__


class NoteAgendasError(Exception):
    """server 안건 행을 읽거나 쓰지 못했습니다. 다음 확정에서 다시 하면 될 수 있습니다."""


class NoteAgendasRejectedError(NoteAgendasError):
    """server 가 요청을 거절했습니다. 같은 요청을 다시 해도 같습니다."""
