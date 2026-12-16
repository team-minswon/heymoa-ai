import logging
from datetime import UTC, datetime
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.scope_deletion import ChatDeletedHandler, ProjectDeletedHandler
from heymoa.infrastructure.workers.queue_events import (
    parse_chat_deleted,
    parse_project_deleted,
    subscribe,
)

TARGET = "0K9GVJT2C4Q3A"
NOW = datetime(2026, 10, 23, 1, 0, 2, tzinfo=UTC)


class FakeScopes:
    def __init__(self) -> None:
        self.projects: list[Tsid] = []
        self.chats: list[Tsid] = []

    async def delete_project(self, project_id: Tsid) -> int:
        self.projects.append(project_id)
        return 3

    async def delete_chat(self, chat_id: Tsid) -> int:
        self.chats.append(chat_id)
        return 4


async def test_프로젝트와_채팅을_각각_지우고_INFO를_남깁니다(caplog: Any) -> None:
    scopes = FakeScopes()
    with caplog.at_level(logging.INFO):
        await subscribe(parse_project_deleted, ProjectDeletedHandler(scopes, clock=lambda: NOW))(
            {"projectId": TARGET, "deletedAt": "2026-10-23T01:00:00Z"}
        )
        await subscribe(parse_chat_deleted, ChatDeletedHandler(scopes, clock=lambda: NOW))(
            {"chatId": TARGET, "deletedAt": "2026-10-23T01:00:00+09:00"}
        )

    assert (scopes.projects, scopes.chats) == ([parse_tsid(TARGET)], [parse_tsid(TARGET)])
    messages = [r.getMessage() for r in caplog.records if "정리 완료" in r.getMessage()]
    assert messages == [
        f"삭제된 프로젝트 정리 완료: project_id={TARGET} rows=3 lag_ms=2000",
        f"삭제된 채팅 정리 완료: chat_id={TARGET} rows=4 lag_ms=32402000",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"deletedAt": "2026-10-23T01:00:00Z"},
        {"projectId": "x", "deletedAt": "2026-10-23T01:00:00Z"},
        {"projectId": TARGET},
        {"projectId": TARGET, "deletedAt": "2026-10-23T01:00:00"},
        {"projectId": TARGET, "deletedAt": 1},
    ],
)
async def test_계약과_다른_페이로드는_지우지_않고_ValueError입니다(payload: dict[str, Any]) -> None:
    scopes = FakeScopes()
    with pytest.raises(ValueError):
        await subscribe(parse_project_deleted, ProjectDeletedHandler(scopes))(payload)
    assert scopes.projects == []
