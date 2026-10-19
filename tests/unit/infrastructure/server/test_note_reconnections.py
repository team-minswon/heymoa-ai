import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult
from heymoa.application.services.note_reconnection import NoteReconnectionService
from heymoa.infrastructure.server.note_reconnections import HttpNoteReconnectionRequests
from heymoa.infrastructure.server.schemas.note_reconnections import (
    ReconnectionInputBody,
    ReconnectionResultBody,
)

FIXTURES = Path(__file__).parents[3] / "fixtures" / "note_reconnection"


def _input() -> NoteReconnection:
    return ReconnectionInputBody.model_validate_json(
        (FIXTURES / "input.json").read_text()
    ).to_input()


def _result() -> ReconnectionResult:
    return ReconnectionResultBody.model_validate_json(
        (FIXTURES / "result.json").read_text()
    ).to_result()


class _Judge:
    def __init__(self, answer: ReconnectionResult | BaseException) -> None:
        self.answer = answer
        self.calls = 0

    async def reconnect(self, inputs: NoteReconnection) -> ReconnectionResult:
        self.calls += 1
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def _payload() -> dict[str, str]:
    inputs = _input()
    return {
        "requestId": inputs.request_id,
        "projectId": inputs.project_id,
        "requestedAt": "2026-10-19T00:00:00Z",
    }


@pytest.mark.asyncio
async def test_server_fixture를_전용_get과_post로_왕복합니다() -> None:
    sent: list[Any] = []

    def transport(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert (
                request.url.path
                == f"/internal/v1/note-deletion-reconnections/{_input().request_id}"
            )
            return httpx.Response(200, json=json.loads((FIXTURES / "input.json").read_text()))
        assert (
            request.url.path
            == f"/internal/v1/callbacks/note-deletion-reconnections/{_input().request_id}"
        )
        sent.append(json.loads(request.content))
        return httpx.Response(204)

    judge = _Judge(_result())
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(transport)
    ) as client:
        assert await NoteReconnectionService(HttpNoteReconnectionRequests(client), judge, 1)(
            _payload()
        )
    assert sent == [json.loads((FIXTURES / "result.json").read_text())]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,status,code,terminal",
    [
        ("GET", 404, "MEETING_ANALYSIS_REQUEST_NOT_FOUND", True),
        ("GET", 404, "NOT_FOUND", False),
        ("GET", 500, "INTERNAL_SERVER_ERROR", False),
        ("POST", 204, None, True),
        ("POST", 404, "MEETING_ANALYSIS_REQUEST_NOT_FOUND", True),
        ("POST", 409, "MEETING_ANALYSIS_CONFLICT", True),
        ("POST", 409, "OTHER_CONFLICT", False),
        ("POST", 404, "NOT_FOUND", False),
        ("POST", 400, "BAD_REQUEST", False),
        ("POST", 503, "UNAVAILABLE", False),
    ],
)
async def test_endpoint별_오류코드로만_종결합니다(
    method: str, status: int, code: str | None, terminal: bool
) -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, json={"success": False, "data": None, "error": {"code": code, "details": None}}
        )

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(transport)
    ) as client:
        requests = HttpNoteReconnectionRequests(client)
        call = (
            requests.fetch(_input().request_id) if method == "GET" else requests.submit(_result())
        )
        if terminal:
            assert await call is None
        else:
            with pytest.raises(httpx.HTTPStatusError):
                await call


class _Requests:
    def __init__(self, inputs: NoteReconnection | None) -> None:
        self.inputs = inputs
        self.sent: list[ReconnectionResult] = []

    async def fetch(self, request_id: str) -> NoteReconnection | None:
        return self.inputs

    async def submit(self, result: ReconnectionResult) -> None:
        self.sent.append(result)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "boundary", ["no_successor", "no_predecessor", "equal", "future", "no_items"]
)
async def test_유효한_선후행_쌍이_없으면_모델을_호출하지_않습니다(boundary: str) -> None:
    inputs = _input()
    group = inputs.groups[0]
    if boundary == "no_successor":
        inputs = replace(inputs, groups=(replace(group, successors=()),))
    elif boundary == "no_predecessor":
        inputs = replace(inputs, groups=(replace(group, predecessors=()),))
    elif boundary == "no_items":
        inputs = replace(
            inputs,
            groups=(
                replace(
                    group,
                    successors=(replace(group.successors[0], proposal_ids=(), agenda_ids=()),),
                ),
            ),
        )
    else:
        earlier, later = inputs.meetings
        stamp = later.started_at if boundary == "equal" else later.started_at.replace(year=2027)
        inputs = replace(inputs, meetings=(replace(earlier, started_at=stamp), later))
    requests, judge = _Requests(inputs), _Judge(AssertionError("모델 무호출이어야 합니다"))
    await NoteReconnectionService(requests, judge, 1)(_payload())
    assert (judge.calls, requests.sent[0].status, requests.sent[0].groups[0].meeting_links) == (
        0,
        "SUCCEEDED",
        (),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [RuntimeError("모델 실패"), replace(_result(), groups=())])
async def test_모델_실패와_그룹_누락은_빈_성공으로_숨기지_않습니다(
    answer: ReconnectionResult | Exception,
) -> None:
    requests = _Requests(_input())
    await NoteReconnectionService(requests, _Judge(answer), 1)(_payload())
    assert (requests.sent[0].status, requests.sent[0].groups) == ("FAILED", ())


@pytest.mark.asyncio
async def test_취소는_실패_callback으로_바꾸지_않습니다() -> None:
    requests = _Requests(_input())
    with pytest.raises(asyncio.CancelledError):
        await NoteReconnectionService(requests, _Judge(asyncio.CancelledError()), 1)(_payload())
    assert requests.sent == []


@pytest.mark.asyncio
async def test_완료되거나_삭제된_요청은_모델과_callback을_생략합니다() -> None:
    requests, judge = _Requests(None), _Judge(_result())
    assert await NoteReconnectionService(requests, judge, 1)(_payload())
    assert (judge.calls, requests.sent) == (0, [])
