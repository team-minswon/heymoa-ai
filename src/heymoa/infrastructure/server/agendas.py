"""heymoa-server 의 노트 안건 행을 읽고 통째로 교체합니다. 이름만 옮기고 판정은 하지 않습니다."""

import httpx
from pydantic import ValidationError

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.agendas import (
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.infrastructure.server.live_mapping import parse_wire_tsid, to_wire_tsid
from heymoa.infrastructure.server.schemas.agendas import (
    AgendaWriteBody,
    NoteAgendasBody,
    NoteAgendasRequest,
)
from heymoa.infrastructure.server.schemas.envelope import SuccessResponse

__all__ = ["HttpNoteAgendas"]

_RETRYABLE_CLIENT_ERRORS = frozenset({408, 429})
"""다시 하면 달라질 수 있는 4xx 입니다. 인증 실패(401·403)는 재시도하지 않습니다 — 같은 토큰을 쓰는 실시간 lane 이
`BLOCKED_AUTH` 로 서고, 안건 대기 조회는 그 lane 의 회의를 집지 않습니다."""
_MEETING_ENDED = 409
"""회의가 끝난 노트의 회의 중 쓰기입니다(server 가 노트 잠금 아래에서 판정)."""


class HttpNoteAgendas:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        path = _path(note_id)
        try:
            response = await self._client.get(path)
        except httpx.HTTPError as error:
            raise NoteAgendasError(f"{path}: {type(error).__name__}") from error
        return _to_agendas(_read_body(response, path), path)

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        path = _path(note_id)
        if agendas.as_of_sequence is None:
            raise NoteAgendasRejectedError(f"{path}: 반영한 발화 sequence 없이 쓸 수 없습니다")
        request = NoteAgendasRequest(
            as_of_sequence=agendas.as_of_sequence,
            agendas=tuple(_to_write(a) for a in agendas.agendas),
        )
        try:
            response = await self._client.put(
                path,
                content=request.model_dump_json(exclude_none=True),
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as error:
            raise NoteAgendasError(f"{path}: {type(error).__name__}") from error
        return _to_agendas(_read_body(response, path), path)


def _path(note_id: Tsid) -> str:
    return f"/internal/v1/notes/{to_wire_tsid(note_id)}/agendas"


def _to_write(agenda: AgendaDto) -> AgendaWriteBody:
    return AgendaWriteBody(
        agenda_id=None if agenda.agenda_id is None else to_wire_tsid(agenda.agenda_id),
        ref=agenda.ref,
        title=agenda.title,
        completed=agenda.completed,
        proposal_ids=tuple(to_wire_tsid(p) for p in agenda.proposal_ids),
    )


def _read_body(response: httpx.Response, path: str) -> NoteAgendasBody:
    status = response.status_code
    if status == _MEETING_ENDED:
        raise NoteMeetingEndedError(f"{path}: 회의가 끝난 노트입니다")
    if 400 <= status < 500 and status not in _RETRYABLE_CLIENT_ERRORS:
        raise NoteAgendasRejectedError(f"{path}: server가 {status}로 거절했습니다")
    if status != 200:
        raise NoteAgendasError(f"{path}: server가 {status}로 답했습니다")
    try:
        return SuccessResponse[NoteAgendasBody].model_validate_json(response.content).data
    except ValidationError as error:
        raise NoteAgendasError(f"{path}: 응답을 읽지 못했습니다") from error


def _to_agendas(body: NoteAgendasBody, path: str) -> NoteAgendasDto:
    try:
        return NoteAgendasDto(
            as_of_sequence=body.as_of_sequence,
            agendas=tuple(
                AgendaDto(
                    agenda_id=parse_wire_tsid(a.agenda_id, path),
                    ref=None,
                    title=a.title,
                    completed=a.completed,
                    proposal_ids=tuple(parse_wire_tsid(p, path) for p in a.proposal_ids),
                )
                for a in body.agendas
            ),
        )
    except (LiveContractError, ValueError) as error:
        raise NoteAgendasError(f"{path}: 안건 행이 규칙에 맞지 않습니다") from error
