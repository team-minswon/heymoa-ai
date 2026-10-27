"""server 가 회의 검토를 확정했다는 `MEETING_REVIEW_APPROVED` 를 받아 두 색인을 따라잡습니다 (APP-1462).

지식 색인(프로젝트에 반영한 항목)과 회의록 항목 색인(회의록에만 남긴 항목)을 사건의 승인 판까지 따라잡습니다.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge_index import ProjectIndexCatchUp

__all__ = ["MeetingReviewApprovedHandler"]

logger = logging.getLogger(__name__)

_SETTLED = frozenset({KnowledgeReadFailure.NOT_FOUND, KnowledgeReadFailure.ACCESS_DENIED})
"""다시 받아도 결과가 바뀌지 않는 실패입니다. 프로젝트가 지워졌거나 승인자가 더는 멤버가 아닙니다.
다음 승인 사건이 그 프로젝트를 다시 따라잡습니다(spec F1). 내부 토큰이 틀린 `UNAUTHORIZED` 는 여기 없습니다 —
설정을 고치면 같은 사건이 성공하므로 메시지를 남깁니다."""


@dataclass(frozen=True, slots=True)
class _Approval:
    project_id: Tsid
    workspace_id: Tsid
    note_id: Tsid
    approval_version: int
    approved_by: Tsid
    approved_at: datetime


class MeetingReviewApprovedHandler:
    def __init__(
        self,
        knowledge: ProjectIndexCatchUp,
        records: ProjectIndexCatchUp,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._axes = (("knowledge", knowledge), ("meeting_records", records))
        self._clock = clock

    async def __call__(self, payload: Mapping[str, Any]) -> None:
        """한 축이 실패해도 다른 축은 따라잡습니다. 다시 받아야 하는 실패가 있으면 둘 다 끝난 뒤 던집니다.

        모양이 틀리면 `ValueError` 를 던집니다. 메시지가 남아 DLQ 로 갑니다. 두 축은 판 비교로 멱등이라 같은
        사건을 다시 받아도 결과가 같습니다.
        """
        approval = _parse(payload)
        reader = KnowledgeReaderDto(approval.workspace_id, approval.approved_by)
        outcomes: dict[str, str] = {}
        failure: Exception | None = None
        for axis, sync in self._axes:
            try:
                await sync.catch_up(reader, approval.project_id, approval.approval_version)
                outcomes[axis] = "caught_up"
            except KnowledgeReadError as error:
                outcomes[axis] = error.code.value
                if error.code not in _SETTLED:
                    failure = failure or error
            except Exception as error:
                outcomes[axis] = type(error).__name__
                failure = failure or error
        denied = KnowledgeReadFailure.ACCESS_DENIED.value in outcomes.values()
        logger.log(
            logging.WARNING if denied else logging.INFO,
            "회의 승인 색인 따라잡기: project_id=%s note_id=%s approval_version=%d "
            "knowledge=%s meeting_records=%s lag_ms=%d",
            approval.project_id,
            approval.note_id,
            approval.approval_version,
            outcomes["knowledge"],
            outcomes["meeting_records"],
            int((self._clock() - approval.approved_at).total_seconds() * 1000),
        )
        if failure is not None:
            raise failure


def _parse(payload: Mapping[str, Any]) -> _Approval:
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
    return _Approval(project_id, workspace_id, note_id, version, approved_by, approved_at)
