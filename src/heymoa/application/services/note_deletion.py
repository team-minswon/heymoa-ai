"""server 가 노트를 지웠다는 `NOTE_DELETED` 를 받아 ai 쪽 행을 지웁니다 (APP-711)."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deleted_notes import DeletedNotes, NoteDeletion

__all__ = ["NoteDeletedHandler"]

logger = logging.getLogger(__name__)


class NoteDeletedHandler:
    def __init__(
        self,
        notes: DeletedNotes,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._notes = notes
        self._clock = clock

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        """모양이 틀리면 `ValueError` 를 던집니다. 메시지가 남아 DLQ 로 갑니다."""
        deletion = _parse(payload)
        rows = await self._notes.purge(deletion)
        lag_ms = int((self._clock() - deletion.deleted_at).total_seconds() * 1000)
        logger.info(
            "삭제된 노트 정리 완료: note_id=%s rows=%d lag_ms=%d",
            deletion.note_id,
            rows,
            lag_ms,
        )


def _parse(payload: Mapping[str, Any]) -> NoteDeletion:
    try:
        note_id = parse_tsid(payload["noteId"])
        deleted_at = datetime.fromisoformat(payload["deletedAt"])
        ids = payload.get("analysisRequestIds") or []
    except (KeyError, TypeError) as error:
        raise ValueError(f"NOTE_DELETED 페이로드가 계약과 다릅니다: {error!r}") from error
    if deleted_at.tzinfo is None:
        raise ValueError("NOTE_DELETED 의 deletedAt 에 시간대가 없습니다")
    if not isinstance(ids, list) or not all(isinstance(value, str) for value in ids):
        raise ValueError("NOTE_DELETED 의 analysisRequestIds 가 문자열 목록이 아닙니다")
    truncated = payload.get("analysisRequestIdsTruncated") is True
    return NoteDeletion(note_id, deleted_at, None if truncated else tuple(ids))
