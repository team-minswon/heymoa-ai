import logging

import httpx
from pydantic import BaseModel

from heymoa.application.dto.notes import NoteSnapshot, WorkspaceNotes
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.read_retry import get_with_retry
from heymoa.infrastructure.server.schemas import NoteContextBody, WorkspaceNotesBody

__all__ = ["HttpContextSource"]

logger = logging.getLogger(__name__)


class HttpContextSource(ContextSource):
    """`{success, data, error}` 봉투를 벗겨 `data`만 씁니다."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def note(self, note_id: str) -> NoteSnapshot:
        body = await self._get(f"/internal/v1/notes/{note_id}/context", NoteContextBody)
        return body.to_snapshot()

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        body = await self._get(f"/internal/v1/workspaces/{workspace_id}/notes", WorkspaceNotesBody)
        return WorkspaceNotes(
            workspace_id=workspace_id,
            notes=tuple(note.to_brief() for note in body.notes),
        )

    async def _get[B: BaseModel](self, path: str, body_type: type[B]) -> B:
        """네트워크·상태 코드·JSON·스키마 실패를 전부 여기서 좁힙니다.

        하나라도 밖으로 새면 컨텍스트 문제가 다른 실패 코드로 기록됩니다.
        """
        try:
            response = await get_with_retry(
                self._client,
                path,
                self._retry,
                headers={INTERNAL_TOKEN_HEADER: self._token},
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if data is None:
                raise ContextUnavailableError(f"{path}: data가 비어 있습니다")
            return body_type.model_validate(data)
        except ContextUnavailableError:
            raise
        except Exception as exc:
            # 예외 원문을 메시지에 넣지 않습니다. 검증 실패 문자열에는 전사 본문이
            # 통째로 담겨서 일반 로그에 회의 녹취가 섞입니다. 원인은 `__cause__`로만.
            # 채팅은 이 예외를 '못 읽음' 으로 접고 로그를 안 남겨서, 어긋난 자리는 여기서 남깁니다.
            logger.warning(
                "서버 컨텍스트를 읽지 못했습니다: path=%s error_type=%s %s",
                path,
                type(exc).__name__,
                failure_where(exc),
            )
            raise ContextUnavailableError(f"{path}: {type(exc).__name__}") from exc
