import json
from typing import Any

import httpx
import pytest

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.interfaces.agendas import (
    NoteAgendasError,
    NoteAgendasRejectedError,
    NoteMeetingEndedError,
)
from heymoa.infrastructure.server.agendas import HttpNoteAgendas

NOTE, AGENDA, PROPOSAL = new_tsid(), new_tsid(), new_tsid()
ROW = {
    "asOfSequence": 40,
    "agendas": [
        {
            "agendaId": AGENDA.to_string(),
            "title": "예산",
            "completed": False,
            "proposalIds": [PROPOSAL.to_string()],
        }
    ],
}


def _agendas(status: int, body: dict[str, Any], seen: list[httpx.Request]) -> HttpNoteAgendas:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        envelope = {"success": True, "data": body, "error": None}
        return httpx.Response(status, json=envelope if status == 200 else body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return HttpNoteAgendas(client)


async def test_load_reads_members() -> None:
    loaded = await _agendas(200, ROW, []).load_agendas(NOTE)
    assert loaded.agendas[0].proposal_ids == (PROPOSAL,)


async def test_save_sends_ref_for_new_agenda() -> None:
    seen: list[httpx.Request] = []
    new = AgendaDto(None, "new-3", "일정", False, (PROPOSAL,))
    await _agendas(200, ROW, seen).save_agendas(NOTE, NoteAgendasDto(41, (new,)))
    assert json.loads(seen[0].content) == {
        "asOfSequence": 41,
        "agendas": [
            {
                "ref": "new-3",
                "title": "일정",
                "completed": False,
                "proposalIds": [PROPOSAL.to_string()],
            }
        ],
    }


async def test_conflict_means_meeting_ended() -> None:
    with pytest.raises(NoteMeetingEndedError):
        await _agendas(409, {}, []).save_agendas(NOTE, NoteAgendasDto(41, ()))


async def test_bad_request_is_rejected() -> None:
    with pytest.raises(NoteAgendasRejectedError):
        await _agendas(400, {}, []).load_agendas(NOTE)


async def test_server_error_is_retryable() -> None:
    with pytest.raises(NoteAgendasError) as caught:
        await _agendas(503, {}, []).load_agendas(NOTE)
    assert not isinstance(caught.value, NoteAgendasRejectedError)


async def test_auth_failure_is_retryable_not_rejected() -> None:
    """토큰을 고치면 풀리는 실패라, 거절로 소비하면 묶음이 다시 쌓일 때까지 그 회의를 놓칩니다."""
    with pytest.raises(NoteAgendasError) as caught:
        await _agendas(401, {}, []).load_agendas(NOTE)
    assert not isinstance(caught.value, NoteAgendasRejectedError)
