"""server 가 큐로 보내는 사건의 wire(camelCase)를 우리 DTO 로 바꿉니다.

모양이 틀리면 `ValueError` 입니다. 처리기 안에서 터지므로 메시지가 남아 재배달 끝에 DLQ 로 갑니다.
"""

from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from functools import partial
from typing import Any

from heymoa.application.dto.queue_events import (
    MeetingAnalysisRequestedDto,
    MeetingReviewApprovedDto,
    NoteReconnectionRequestedDto,
    ScopeDeletedDto,
)
from heymoa.application.identifiers.tsid import parse_tsid, validate_tsid_wire
from heymoa.application.interfaces.deleted_notes import NoteDeletionDto

__all__ = [
    "parse_chat_deleted",
    "parse_meeting_analysis_requested",
    "parse_meeting_review_approved",
    "parse_note_deleted",
    "parse_note_reconnection_requested",
    "parse_project_deleted",
    "subscribe",
]


def subscribe[E, R](
    parse: Callable[[Mapping[str, Any]], E], handle: Callable[[E], Awaitable[R]]
) -> Callable[[Mapping[str, Any]], Awaitable[R]]:
    """큐 소비자가 받는 처리기입니다. wire 를 읽어 처리기에 우리 DTO 만 넘깁니다."""

    async def handler(payload: Mapping[str, Any]) -> R:
        return await handle(parse(payload))

    return handler


def _parse_scope(event: str, key: str, payload: Mapping[str, Any]) -> ScopeDeletedDto:
    try:
        target = parse_tsid(payload[key])
        deleted_at = datetime.fromisoformat(payload["deletedAt"])
    except (KeyError, TypeError) as error:
        raise ValueError(f"{event} 페이로드가 계약과 다릅니다: {error!r}") from error
    if deleted_at.tzinfo is None:
        raise ValueError(f"{event} 의 deletedAt 에 시간대가 없습니다")
    return ScopeDeletedDto(target, deleted_at)


def parse_note_deleted(payload: Mapping[str, Any]) -> NoteDeletionDto:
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


def parse_meeting_review_approved(payload: Mapping[str, Any]) -> MeetingReviewApprovedDto:
    try:
        project_id = parse_tsid(payload["projectId"])
        workspace_id = parse_tsid(payload["workspaceId"])
        note_id = parse_tsid(payload["noteId"])
        approved_by = parse_tsid(payload["approvedBy"])
        version = payload["approvalVersion"]
        approved_at = datetime.fromisoformat(payload["approvedAt"])
    except (KeyError, TypeError) as error:
        raise ValueError(
            f"MEETING_REVIEW_APPROVED 페이로드가 계약과 다릅니다: {error!r}"
        ) from error
    if type(version) is not int or version < 0:
        raise ValueError("MEETING_REVIEW_APPROVED 의 승인 판은 0 이상의 정수여야 합니다")
    if approved_at.tzinfo is None:
        raise ValueError("MEETING_REVIEW_APPROVED 의 approvedAt 에 시간대가 없습니다")
    return MeetingReviewApprovedDto(
        project_id, workspace_id, note_id, version, approved_by, approved_at
    )


def parse_note_reconnection_requested(payload: Mapping[str, Any]) -> NoteReconnectionRequestedDto:
    try:
        request_id = validate_tsid_wire(payload["requestId"])
        project_id = validate_tsid_wire(payload["projectId"])
        requested_at = datetime.fromisoformat(payload["requestedAt"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("재연결 요청 메시지의 모양이 다릅니다") from error
    if requested_at.utcoffset() is None:
        raise ValueError("재연결 요청 시각에 시간대가 없습니다")
    return NoteReconnectionRequestedDto(request_id, project_id)


def parse_meeting_analysis_requested(payload: Mapping[str, Any]) -> MeetingAnalysisRequestedDto:
    try:
        request_id = parse_tsid(payload["requestId"])
        requested_at = datetime.fromisoformat(payload["requestedAt"])
    except (KeyError, TypeError) as error:
        raise ValueError("회의 분석 요청 메시지의 모양이 다릅니다") from error
    if requested_at.tzinfo is None:
        raise ValueError("요청 시각에 시간대가 없습니다")
    return MeetingAnalysisRequestedDto(request_id, requested_at)


parse_project_deleted = partial(_parse_scope, "PROJECT_DELETED", "projectId")
parse_chat_deleted = partial(_parse_scope, "CHAT_DELETED", "chatId")
