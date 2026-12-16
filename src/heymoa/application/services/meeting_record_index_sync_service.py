"""회의록 항목 색인을 서버의 승인 버전까지 따라잡습니다."""

from heymoa.application.dto.meeting_record import MeetingRecordChangesReadDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.search.meeting_record_index import (
    MeetingRecordChanges,
    MeetingRecordIndexRepository,
)

__all__ = ["MeetingRecordIndexSyncService"]


class MeetingRecordIndexSyncService:
    def __init__(
        self,
        changes: MeetingRecordChanges,
        index: MeetingRecordIndexRepository,
        conflict_attempts: int,
    ) -> None:
        self._changes = changes
        self._index = index
        self._conflict_attempts = conflict_attempts

    async def catch_up(
        self, reader: KnowledgeReaderDto, project_id: Tsid, expected_version: int
    ) -> None:
        """회의록 항목 색인을 `expected_version` 까지 따라잡습니다. 색인이 이미 그 이상이면 서버를 읽지 않습니다.

        이어 읽는 사이 판이 올라 서버가 CONFLICT 로 답하면 같은 판부터 처음부터 다시 읽습니다.

        Raises:
            KnowledgeReadError: 서버가 읽어 주지 못할 때 올립니다. 충돌이 상한만큼 이어지면 UNAVAILABLE 입니다.
        """
        indexed = await self._index.find_version(project_id)
        if indexed is not None and indexed >= expected_version:
            return
        since = indexed or 0
        for _ in range(self._conflict_attempts):
            try:
                version = await self._apply_pages(reader, project_id, since)
            except KnowledgeReadError as error:
                if error.code is not KnowledgeReadFailure.CONFLICT:
                    raise
                continue
            if version is not None:
                await self._index.advance_version(project_id, version)
            return
        raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)

    async def _apply_pages(
        self, reader: KnowledgeReaderDto, project_id: Tsid, since: int
    ) -> int | None:
        """`since` 뒤의 변경분을 끝까지 읽어 씁니다.

        Returns:
            마지막 쪽의 승인 버전입니다. 더 새 판의 따라잡기가 이미 쓰고 있으면 None 입니다.
        """
        query = MeetingRecordChangesReadDto(project_id, since)
        while True:
            changes = await self._changes.read_changes(reader, query)
            version = changes.approval_version
            if not await self._index.apply_changes(project_id, version, changes.items):
                return None
            if changes.cursor is None:
                return version
            query = MeetingRecordChangesReadDto(project_id, since, changes.cursor)
