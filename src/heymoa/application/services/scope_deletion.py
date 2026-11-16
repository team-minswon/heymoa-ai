"""server 가 프로젝트·채팅을 지웠다는 `PROJECT_DELETED`·`CHAT_DELETED` 를 받아 ai 쪽 행을 지웁니다 (APP-1379)."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from heymoa.application.dto.queue_events import ScopeDeletedDto
from heymoa.application.interfaces.deleted_scopes import DeletedScopeRepository

__all__ = ["ChatDeletedHandler", "ProjectDeletedHandler"]

logger = logging.getLogger(__name__)

_Clock = Callable[[], datetime]


class ProjectDeletedHandler:
    def __init__(
        self, scopes: DeletedScopeRepository, *, clock: _Clock = lambda: datetime.now(UTC)
    ):
        self._scopes = scopes
        self._clock = clock

    async def __call__(self, event: ScopeDeletedDto) -> None:
        project_id, deleted_at = event.target_id, event.deleted_at
        rows = await self._scopes.delete_project(project_id)
        logger.info(
            "삭제된 프로젝트 정리 완료: project_id=%s rows=%d lag_ms=%d",
            project_id,
            rows,
            _lag_ms(self._clock, deleted_at),
        )


class ChatDeletedHandler:
    def __init__(
        self, scopes: DeletedScopeRepository, *, clock: _Clock = lambda: datetime.now(UTC)
    ):
        self._scopes = scopes
        self._clock = clock

    async def __call__(self, event: ScopeDeletedDto) -> None:
        chat_id, deleted_at = event.target_id, event.deleted_at
        rows = await self._scopes.delete_chat(chat_id)
        logger.info(
            "삭제된 채팅 정리 완료: chat_id=%s rows=%d lag_ms=%d",
            chat_id,
            rows,
            _lag_ms(self._clock, deleted_at),
        )


def _lag_ms(clock: _Clock, deleted_at: datetime) -> int:
    return int((clock() - deleted_at).total_seconds() * 1000)
