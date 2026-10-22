"""server 가 프로젝트·채팅을 지웠다는 `PROJECT_DELETED`·`CHAT_DELETED` 를 받아 ai 쪽 행을 지웁니다 (APP-1379)."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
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

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        """모양이 틀리면 `ValueError` 를 던집니다. 메시지가 남아 DLQ 로 갑니다."""
        project_id, deleted_at = _parse("PROJECT_DELETED", "projectId", payload)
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

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        """모양이 틀리면 `ValueError` 를 던집니다. 메시지가 남아 DLQ 로 갑니다."""
        chat_id, deleted_at = _parse("CHAT_DELETED", "chatId", payload)
        rows = await self._scopes.delete_chat(chat_id)
        logger.info(
            "삭제된 채팅 정리 완료: chat_id=%s rows=%d lag_ms=%d",
            chat_id,
            rows,
            _lag_ms(self._clock, deleted_at),
        )


def _parse(event: str, key: str, payload: Mapping[str, Any]) -> tuple[Tsid, datetime]:
    try:
        target = parse_tsid(payload[key])
        deleted_at = datetime.fromisoformat(payload["deletedAt"])
    except (KeyError, TypeError) as error:
        raise ValueError(f"{event} 페이로드가 계약과 다릅니다: {error!r}") from error
    if deleted_at.tzinfo is None:
        raise ValueError(f"{event} 의 deletedAt 에 시간대가 없습니다")
    return target, deleted_at


def _lag_ms(clock: _Clock, deleted_at: datetime) -> int:
    return int((clock() - deleted_at).total_seconds() * 1000)
