"""큐로 온 회의 분석 요청 — 본문을 되묻고 실행에 넘깁니다 (APP-751)."""

import logging
from datetime import UTC, datetime
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.run import (
    MeetingInputConflictError,
    MeetingNoteDeletedError,
    MeetingResultRejectedError,
    MeetingRunConflictError,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_analysis_queue import QueuedMeetingAnalysis

REQUEST_ID = "0000000000001"
PAYLOAD = {
    "requestId": REQUEST_ID,
    "noteId": "0000000000009",
    "requestedAt": "2026-09-29T10:00:00Z",
}


class Requests:
    def __init__(self, request: Any) -> None:
        self.request = request
        self.fetched: list[Tsid] = []

    async def fetch(self, request_id: Tsid) -> MeetingAnalysisRequest | None:
        self.fetched.append(request_id)
        return self.request  # type: ignore[no-any-return]


class Execution:
    def __init__(self, outcome: bool | Exception = True) -> None:
        self.outcome = outcome
        self.calls: list[tuple[Any, datetime]] = []

    async def execute_queued(self, request: MeetingAnalysisRequest, requested_at: datetime) -> bool:
        self.calls.append((request, requested_at))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class Request:
    """본문 대역입니다. 로그에 실리면 안 되는 전사를 품습니다."""

    request_id = parse_tsid(REQUEST_ID)
    transcript = "비밀 전사 문장"


def _handler(request: Any = None, outcome: bool | Exception = True) -> Any:
    requests = Requests(Request() if request is None else request)
    execution = Execution(outcome)
    return QueuedMeetingAnalysis(requests, execution), requests, execution  # type: ignore[arg-type]


@pytest.mark.parametrize("outcome", [True, False])
async def test_본문을_되물어_요청_시각과_함께_실행에_넘깁니다(outcome: bool) -> None:
    handler, requests, execution = _handler(outcome=outcome)

    assert await handler(PAYLOAD) is outcome

    assert requests.fetched == [parse_tsid(REQUEST_ID)]
    [(request, requested_at)] = execution.calls
    assert request.request_id == parse_tsid(REQUEST_ID)
    assert requested_at == datetime(2026, 9, 29, 10, tzinfo=UTC)


async def test_server_에_없는_요청은_INFO_로_남기고_지웁니다(caplog: Any) -> None:
    requests = Requests(None)
    execution = Execution()
    handler = QueuedMeetingAnalysis(requests, execution)  # type: ignore[arg-type]

    with caplog.at_level(logging.INFO):
        assert await handler(PAYLOAD) is True

    assert execution.calls == []
    assert [record.levelno for record in caplog.records] == [logging.INFO]
    assert REQUEST_ID in caplog.text


async def test_지운_노트의_요청은_INFO_로_남기고_지웁니다(caplog: Any) -> None:
    handler, _, _ = _handler(outcome=MeetingNoteDeletedError("지운 노트"))

    with caplog.at_level(logging.INFO):
        assert await handler(PAYLOAD) is True

    assert [record.levelno for record in caplog.records] == [logging.INFO]


async def test_다른_실패는_올려_메시지를_남깁니다() -> None:
    handler, _, _ = _handler(outcome=MeetingRunConflictError("입력이 다릅니다"))

    with pytest.raises(MeetingRunConflictError):
        await handler(PAYLOAD)


@pytest.mark.parametrize(
    "payload",
    [
        {**PAYLOAD, "requestId": "bad"},
        {**PAYLOAD, "requestedAt": "어제"},
        {**PAYLOAD, "requestedAt": "2026-09-29T10:00:00"},
        {"requestId": REQUEST_ID},
    ],
    ids=["요청ID", "시각", "시간대_없음", "빠짐"],
)
async def test_모양이_틀린_메시지는_ValueError_로_남깁니다(payload: dict[str, Any]) -> None:
    handler, requests, _ = _handler()

    with pytest.raises(ValueError):  # noqa: PT011
        await handler(payload)

    assert requests.fetched == []


async def test_되물은_본문이_다른_요청이면_실행하지_않습니다() -> None:
    other = Request()
    other.request_id = Tsid(2)
    handler, _, execution = _handler(request=other)

    with pytest.raises(ValueError):  # noqa: PT011
        await handler(PAYLOAD)

    assert execution.calls == []


@pytest.mark.parametrize(
    "error",
    [MeetingInputConflictError("입력이 다릅니다"), MeetingResultRejectedError("409")],
    ids=["같은_요청의_다른_입력", "callback_409"],
)
async def test_다시_받아도_같은_영구_거절은_ERROR_로_남기고_지웁니다(
    error: Exception, caplog: Any
) -> None:
    """남기면 약 40분 재배달하다 DLQ 로 갑니다. 그동안 결과는 한 번도 안 바뀝니다."""
    handler, _, _ = _handler(outcome=error)

    with caplog.at_level(logging.INFO):
        assert await handler(PAYLOAD) is True

    assert [record.levelno for record in caplog.records] == [logging.ERROR]
