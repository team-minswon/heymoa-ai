"""회의록 항목 변경분 응답의 wire 모델을 담습니다."""

from typing import Annotated

from pydantic import Field, StrictBool, StrictStr

from heymoa.application.dto.meeting_record import MeetingRecordItemDto
from heymoa.application.identifiers.tsid import CanonicalTsid, parse_tsid
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["MeetingRecordChangesBody"]


class _MeetingRecordItemBody(ServerBody):
    item_id: CanonicalTsid
    revision: Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]
    note_id: CanonicalTsid
    content: StrictStr

    def to_value(self) -> MeetingRecordItemDto:
        return MeetingRecordItemDto(
            parse_tsid(self.note_id), parse_tsid(self.item_id), self.revision, self.content
        )


class MeetingRecordChangesBody(ServerBody):
    """`since` 뒤로 승인된 회의록 항목 한 쪽입니다."""

    approval_version: Annotated[int, Field(strict=True, ge=0, le=INT64_MAX)]
    items: list[_MeetingRecordItemBody]
    has_more: StrictBool
    next_cursor: StrictStr | None
