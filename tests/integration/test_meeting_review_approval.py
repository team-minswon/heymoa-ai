"""회의 승인 사건 하나로 두 색인을 따라잡습니다 (APP-1462) — 실제 Postgres, server 는 대역입니다."""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text

from heymoa.application.dto.project_knowledge import KnowledgeReadError
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.meeting_record_index_sync_service import (
    MeetingRecordIndexSyncService,
)
from heymoa.application.services.meeting_review_approval import MeetingReviewApprovedHandler
from heymoa.application.services.project_analysis.project_index_sync_service import (
    ProjectIndexSyncService,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search import MeetingRecordDao, ProjectKnowledgeDao
from heymoa.infrastructure.server.meeting_records import HttpMeetingRecords
from heymoa.infrastructure.server.project_knowledge import HttpProjectKnowledge
from heymoa.infrastructure.workers.queue_events import parse_meeting_review_approved, subscribe
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for

PROJECT = "0K9GVJT2C4Q3A"
NOTE = "0K9GVJT2C4Q30"
PAYLOAD = {
    "projectId": PROJECT,
    "workspaceId": "0K9GVJT2C4Q3E",
    "noteId": NOTE,
    "approvalVersion": 4,
    "approvedBy": "0K9GVJT2C4Q3F",
    "approvedAt": "2026-10-27T08:40:00.123456Z",
}


def _knowledge_page() -> dict[str, Any]:
    item = {
        "reference": {"itemId": "0K9GVJT2C4Q3B", "revision": 1, "type": "APPROVED"},
        "kind": "DECISION",
        "content": "배포는 금요일에 한다",
        "current": True,
        "taskStatus": None,
        "evidence": [],
    }
    body = {"approvalVersion": 4, "items": [item], "endedItemIds": [], "hasMore": False}
    return {"success": True, "data": {**body, "nextCursor": None}, "error": None}


def _record_page() -> dict[str, Any]:
    item = {
        "itemId": "0K9GVJT2C4Q3C",
        "revision": 1,
        "noteId": NOTE,
        "approvalVersion": 4,
        "kind": "ACTION_ITEM",
        "content": "배포 체크리스트를 만든다",
        "evidence": [],
    }
    body = {"approvalVersion": 4, "items": [item], "hasMore": False, "nextCursor": None}
    return {"success": True, "data": body, "error": None}


class _Server:
    """server 의 두 변경분 경로입니다. `records_status` 를 바꾸면 회의록 경로만 그 상태·코드로 답합니다."""

    def __init__(self) -> None:
        self.records_status = 200
        self.records_code: str | None = None
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        if request.url.path.endswith("/knowledge/changes"):
            return httpx.Response(200, json=_knowledge_page())
        if self.records_status != 200:
            error = {"code": self.records_code, "message": "x"}
            body = {"success": False, "data": None, "error": error}
            return httpx.Response(self.records_status, json=body)
        return httpx.Response(200, json=_record_page())


@pytest.fixture
async def database(schema: str) -> AsyncIterator[TransactionRunner]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE project_knowledge_index, project_knowledge_versions, "
                "meeting_record_index, meeting_record_versions"
            )
        )
    engine.dispose()
    made = database_for(schema)
    yield made
    made.engine.dispose()


def _count(schema: str, table: str) -> int:
    engine = create_engine(schema)
    with engine.begin() as conn:
        count = conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
    engine.dispose()
    return int(count)


def _handler(
    database: TransactionRunner, client: httpx.AsyncClient
) -> tuple[Any, ProjectKnowledgeDao, MeetingRecordDao]:
    embeddings = FakeEmbeddings()
    knowledge = ProjectKnowledgeDao(database, embeddings, 64)
    records = MeetingRecordDao(database, embeddings, 64)
    handler = subscribe(
        parse_meeting_review_approved,
        MeetingReviewApprovedHandler(
            ProjectIndexSyncService(HttpProjectKnowledge(client, "t"), knowledge, 3),
            MeetingRecordIndexSyncService(HttpMeetingRecords(client, "t"), records, 3),
        ),
    )
    return handler, knowledge, records


async def test_사건_하나로_두_색인이_그_판까지_따라잡히고_두_번_받아도_같습니다(
    database: TransactionRunner, schema: str
) -> None:
    server = _Server()
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(server)
    ) as client:
        handler, knowledge, records = _handler(database, client)
        await handler(PAYLOAD)
        first = (_count(schema, "project_knowledge_index"), _count(schema, "meeting_record_index"))
        await handler(PAYLOAD)

    project = parse_tsid(PROJECT)
    assert (
        first,
        (_count(schema, "project_knowledge_index"), _count(schema, "meeting_record_index")),
        await knowledge.find_version(project),
        await records.find_version(project),
        len(server.paths),
    ) == ((1, 1), (1, 1), 4, 4, 2), "두 번째 사건은 이미 그 판이라 server 를 읽지 않습니다"


async def test_회의록_경로가_일시_실패하면_지식_축은_따라잡고_메시지를_남긴다(
    database: TransactionRunner, schema: str
) -> None:
    server = _Server()
    server.records_status = 503
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(server)
    ) as client:
        handler, knowledge, records = _handler(database, client)
        with pytest.raises(KnowledgeReadError, match="UNAVAILABLE"):
            await handler(PAYLOAD)

    project = parse_tsid(PROJECT)
    assert (await knowledge.find_version(project), await records.find_version(project)) == (4, None)


async def test_승인자가_멤버가_아니면_기록하고_지운다(
    database: TransactionRunner, schema: str
) -> None:
    """멤버가 아닌 조회 주체에게 server 는 워크스페이스가 없다고 답합니다."""
    server = _Server()
    server.records_status, server.records_code = 404, "WORKSPACE_NOT_FOUND"
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(server)
    ) as client:
        handler, _, records = _handler(database, client)
        await handler(PAYLOAD)

    count = _count(schema, "meeting_record_index")
    assert (await records.find_version(parse_tsid(PROJECT)), count) == (None, 0)


async def test_내부_토큰이_틀려_401_이면_메시지를_남긴다(
    database: TransactionRunner, schema: str
) -> None:
    server = _Server()
    server.records_status, server.records_code = 401, "UNAUTHORIZED"
    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(server)
    ) as client:
        handler, _, _ = _handler(database, client)
        with pytest.raises(KnowledgeReadError, match="UNAUTHORIZED"):
            await handler(PAYLOAD)
