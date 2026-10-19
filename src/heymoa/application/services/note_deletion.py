"""server 가 노트를 지웠다는 `NOTE_DELETED` 를 받아 ai 쪽 행을 지웁니다 (APP-711)."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.deleted_notes import DeletedNoteRepository, NoteDeletionDto

__all__ = ["DeletedNoteSweepService", "NoteDeletedHandler"]

logger = logging.getLogger(__name__)


class NoteDeletedHandler:
    def __init__(
        self,
        notes: DeletedNoteRepository,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._notes = notes
        self._clock = clock

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        """모양이 틀리면 `ValueError` 를 던집니다. 메시지가 남아 DLQ 로 갑니다."""
        deletion = _parse(payload)
        rows = await self._notes.delete_by_note(deletion)
        lag_ms = int((self._clock() - deletion.deleted_at).total_seconds() * 1000)
        logger.info(
            "삭제된 노트 정리 완료: note_id=%s rows=%d lag_ms=%d",
            deletion.note_id,
            rows,
            lag_ms,
        )


SWEEP_WINDOW = timedelta(hours=24)
"""안전망이 다시 보는 표식의 나이입니다. 늦은 쓰기는 분석 타임아웃(7분)·아웃박스 재시도 안에 옵니다."""


class DeletedNoteSweepService:
    """메시지 뒤에 늦게 되살아난 행을 줍는 안전망입니다. 피드·분석 접수의 경합을 한 자리에서 받습니다."""

    def __init__(
        self,
        notes: DeletedNoteRepository,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._notes = notes
        self._clock = clock

    async def tick(self) -> None:
        swept = await self._notes.delete_recently_marked(self._clock() - SWEEP_WINDOW)
        for note_id, rows in swept.items():
            logger.info(
                "회의 삭제 후 남은 참조 데이터를 지웠습니다: note_id=%s rows=%d", note_id, rows
            )


def _parse(payload: Mapping[str, Any]) -> NoteDeletionDto:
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
    project_id = payload.get("projectId")
    version = payload.get("projectApprovalVersion")
    if (project_id is None) != (version is None):
        raise ValueError("NOTE_DELETED 의 프로젝트와 승인 판은 함께 있어야 합니다")
    if version is not None and (type(version) is not int or version < 0):
        raise ValueError("NOTE_DELETED 의 프로젝트 승인 판은 0 이상의 정수여야 합니다")
    return NoteDeletionDto(
        note_id,
        deleted_at,
        None if truncated else tuple(ids),
        None if project_id is None else parse_tsid(project_id),
        version,
    )
