"""회의록 항목 변경분 응답입니다 (APP-1459 server 경로, APP-1462 소비).

항목의 담당·기한·근거는 받아도 쓰지 않습니다. 색인은 검색에 쓰는 것만 두고, 보일 값은 server 가 정본에서 읽습니다.
"""

from typing import Annotated

from pydantic import Field, StrictBool, StrictStr

from heymoa.application.dto.meeting_record import MeetingRecordItemDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeTsid
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["MeetingRecordChangesBody"]


class _MeetingRecordItemBody(ServerBody):
    item_id: KnowledgeTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]
    note_id: KnowledgeTsid
    content: StrictStr

    def to_value(self) -> MeetingRecordItemDto:
        return MeetingRecordItemDto(
            parse_tsid(self.note_id), parse_tsid(self.item_id), self.revision, self.content
        )


class MeetingRecordChangesBody(ServerBody):
    """`since` 뒤로 승인된 회의록 항목입니다. 커서는 첫 쪽의 승인 버전을 고정합니다."""

    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    items: list[_MeetingRecordItemBody]
    has_more: StrictBool
    next_cursor: StrictStr | None
