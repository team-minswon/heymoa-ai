"""`MEETING_REVIEW_APPROVED` 처리 (APP-1462). 두 색인을 사건의 승인 판까지 따라잡습니다."""

import logging
from datetime import UTC, datetime
from typing import Any

import pytest

from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_review_approval import MeetingReviewApprovedHandler
from heymoa.infrastructure.workers.queue_events import parse_meeting_review_approved, subscribe

PROJECT = "0HZX2K7M9Q4AE"
WORKSPACE = "0HZX2K7M9Q4AD"
NOTE = "0HZX2K7M9Q4AB"
APPROVER = "0HZX2K7M9Q4AC"


def _payload(**changes: object) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "projectId": PROJECT,
        "workspaceId": WORKSPACE,
        "noteId": NOTE,
        "approvalVersion": 7,
        "approvedBy": APPROVER,
        "approvedAt": "2026-10-27T08:40:00.123456Z",
    }
    payload.update(changes)
    return {key: value for key, value in payload.items() if value is not ...}


class Sync:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls: list[tuple[KnowledgeReaderDto, Tsid, int]] = []

    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int
    ) -> None:
        self.calls.append((reader, project_id, expected_version))
        if self.failure is not None:
            raise self.failure


def _handler(knowledge: Sync, records: Sync) -> Any:
    return subscribe(
        parse_meeting_review_approved,
        MeetingReviewApprovedHandler(
            knowledge, records, clock=lambda: datetime(2026, 10, 27, 8, 40, 1, tzinfo=UTC)
        ),
    )


async def test_두_축을_승인자로_사건의_판까지_따라잡습니다() -> None:
    knowledge, records = Sync(), Sync()
    await _handler(knowledge, records)(_payload())
    expected = (
        KnowledgeReaderDto(parse_tsid(WORKSPACE), parse_tsid(APPROVER)),
        parse_tsid(PROJECT),
        7,
    )
    assert (knowledge.calls, records.calls) == ([expected], [expected])


@pytest.mark.parametrize(
    "changes",
    [
        {"projectId": ...},
        {"workspaceId": ...},
        {"noteId": ...},
        {"approvedBy": ...},
        {"approvalVersion": ...},
        {"approvedAt": ...},
        {"projectId": "not-a-tsid"},
        {"approvedBy": 42},
        {"approvalVersion": -1},
        {"approvalVersion": True},
        {"approvalVersion": "7"},
        {"approvedAt": "2026-10-27T08:40:00"},
        {"approvedAt": "어제"},
    ],
)
async def test_페이로드가_계약과_다르면_따라잡지_않고_ValueError_입니다(
    changes: dict[str, object],
) -> None:
    knowledge, records = Sync(), Sync()
    with pytest.raises(ValueError):
        await _handler(knowledge, records)(_payload(**changes))
    assert (knowledge.calls, records.calls) == ([], [])


async def test_한_축이_일시_실패해도_다른_축은_따라잡고_끝에_던집니다() -> None:
    unavailable = KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
    knowledge, records = Sync(unavailable), Sync()
    with pytest.raises(KnowledgeReadError, match="UNAVAILABLE"):
        await _handler(knowledge, records)(_payload())
    assert len(records.calls) == 1


async def test_색인_쓰기_실패도_다른_축을_막지_않고_던집니다() -> None:
    knowledge, records = Sync(), Sync(ValueError("본문 임베딩 수가 본문 수와 다릅니다"))
    with pytest.raises(ValueError):
        await _handler(knowledge, records)(_payload())
    assert len(knowledge.calls) == 1


@pytest.mark.parametrize(
    ("failure", "level"),
    [
        (KnowledgeReadFailure.NOT_FOUND, logging.INFO),
        (KnowledgeReadFailure.ACCESS_DENIED, logging.WARNING),
    ],
)
async def test_다시_받아도_같은_실패는_기록하고_지웁니다(
    failure: KnowledgeReadFailure, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    error = KnowledgeReadError(failure)
    with caplog.at_level(logging.INFO):
        await _handler(Sync(error), Sync(error))(_payload())
    record = caplog.records[-1]
    assert (record.levelno, failure.value in record.getMessage()) == (level, True)


async def test_내부_토큰이_틀려_인증되지_않으면_승인자_탈퇴와_달리_메시지를_남긴다() -> None:
    """토큰 설정을 고치면 같은 사건이 성공합니다. 지우면 그 승인은 다음 승인 사건까지 색인에 없습니다."""
    unauthorized = KnowledgeReadError(KnowledgeReadFailure.UNAUTHORIZED)
    with pytest.raises(KnowledgeReadError, match="UNAUTHORIZED"):
        await _handler(Sync(unauthorized), Sync(unauthorized))(_payload())
