"""heymoa-server 노트 안건의 wire 모델을 담습니다."""

from heymoa.infrastructure.server.schemas.base import ServerBody

__all__ = ["AgendaBody", "AgendaWriteBody", "NoteAgendasBody", "NoteAgendasRequest"]


class AgendaBody(ServerBody):
    agenda_id: str
    title: str
    completed: bool
    proposal_ids: tuple[str, ...]


class NoteAgendasBody(ServerBody):
    as_of_sequence: int | None = None
    agendas: tuple[AgendaBody, ...]


class AgendaWriteBody(ServerBody):
    """이어 쓰는 안건은 `agenda_id`, 새 안건은 `ref` 하나만 싣습니다."""

    agenda_id: str | None = None
    ref: str | None = None
    title: str
    completed: bool
    proposal_ids: tuple[str, ...]


class NoteAgendasRequest(ServerBody):
    as_of_sequence: int
    agendas: tuple[AgendaWriteBody, ...]
