"""재연결 판정 실패를 일시 · 결정적으로 갈라 다루는가."""

import json
from pathlib import Path
from typing import Any

import pytest

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult
from heymoa.application.interfaces.deletion.note_reconnection import ReconnectorUnavailableError
from heymoa.application.services.note_reconnection import NoteReconnectionService
from heymoa.infrastructure.server.schemas.note.reconnections import ReconnectionInputBody
from heymoa.infrastructure.workers.queue_events import parse_note_reconnection_requested, subscribe

FIXTURES = Path(__file__).parents[2] / "fixtures" / "note_reconnection"
INPUTS = ReconnectionInputBody.model_validate(
    json.loads((FIXTURES / "input.json").read_text())
).to_input()


class _Requests:
    def __init__(self) -> None:
        self.submitted: list[ReconnectionResult] = []

    async def fetch(self, request_id: str) -> NoteReconnection | None:
        return INPUTS

    async def submit(self, result: ReconnectionResult) -> None:
        self.submitted.append(result)


class _Failing:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def reconnect(self, inputs: NoteReconnection) -> ReconnectionResult:
        raise self._error


def _payload() -> dict[str, Any]:
    return {
        "requestId": INPUTS.request_id,
        "projectId": INPUTS.project_id,
        "requestedAt": "2026-11-16T00:00:00+00:00",
    }


async def test_일시_실패는_올려서_메시지를_남깁니다() -> None:
    """종결하면 제공자가 잠깐 바빴을 뿐인데 재연결이 영영 실패로 굳습니다."""
    requests = _Requests()
    service = subscribe(
        parse_note_reconnection_requested,
        NoteReconnectionService(requests, _Failing(ReconnectorUnavailableError("busy")), 5),
    )

    with pytest.raises(ReconnectorUnavailableError):
        await service(_payload())

    assert requests.submitted == []


async def test_결정적_실패는_FAILED_로_종결합니다() -> None:
    requests = _Requests()
    service = subscribe(
        parse_note_reconnection_requested,
        NoteReconnectionService(requests, _Failing(ValueError("형식")), 5),
    )

    await service(_payload())

    assert [result.status for result in requests.submitted] == ["FAILED"]
