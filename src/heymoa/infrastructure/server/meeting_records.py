"""server 의 회의록 항목 변경분을 읽습니다 (APP-1462)."""

import httpx

from heymoa.application.dto.meeting_record import (
    MeetingRecordChangesDto,
    MeetingRecordChangesReadDto,
)
from heymoa.application.dto.project_knowledge import (
    MAX_PAGE_SIZE,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.infrastructure.server.knowledge_request import get_knowledge, reader_params
from heymoa.infrastructure.server.schemas.meeting_record import MeetingRecordChangesBody

__all__ = ["HttpMeetingRecords"]


class HttpMeetingRecords:
    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: MeetingRecordChangesReadDto
    ) -> MeetingRecordChangesDto:
        params = reader_params(reader, None)
        params.update(since=query.since, limit=MAX_PAGE_SIZE)
        if query.cursor is not None:
            params["cursor"] = query.cursor
        body = await get_knowledge(
            self._client,
            self._token,
            query.project_id,
            "changes",
            params,
            MeetingRecordChangesBody,
            self._retry,
            resource="meeting-records",
        )
        try:
            if body.has_more != (body.next_cursor is not None):
                raise ValueError("이어 읽기 표시와 이어 읽을 자리가 어긋났습니다")
            return MeetingRecordChangesDto(
                body.approval_version,
                tuple(item.to_value() for item in body.items),
                body.next_cursor,
            )
        except ValueError as error:
            raise KnowledgeReadError(KnowledgeReadFailure.INVALID_RESPONSE) from error
