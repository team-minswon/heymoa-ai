"""회의 헤더와 연결 페이지의 재개 위치입니다."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StrictBool, StrictStr, model_validator

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeTsid


class _MeetingBody(ServerBody):
    note_id: KnowledgeTsid
    title: StrictStr
    started_at: datetime


class MeetingQueryBody(ServerBody):
    meetings: list[_MeetingBody]
    has_more: StrictBool
    next_started_at: datetime | None
    next_note_id: KnowledgeTsid | None

    @model_validator(mode="after")
    def _position(self) -> Self:
        if (self.next_started_at is None) != (self.next_note_id is None):
            raise ValueError("회의 목록의 두 위치가 맞지 않습니다")
        if self.has_more != (self.next_note_id is not None):
            raise ValueError("회의 목록의 부분 상태와 위치가 맞지 않습니다")
        return self


class MeetingLinksQueryBody(ServerBody):
    source_note_id: KnowledgeTsid
    request_id: KnowledgeTsid | None
    next_link_index: Annotated[int, Field(strict=True, ge=0)] | None
    next_before_created_at: datetime | None
    next_before_request_id: KnowledgeTsid | None
    meeting_links: list[dict[str, Any]]
    agenda_links: list[dict[str, Any]]
    notes: list[_MeetingBody]
    inspected_links: Annotated[int, Field(strict=True, ge=0)]
    callback_queries: Annotated[int, Field(strict=True, ge=0)]
    has_more: StrictBool
    stop_reason: Literal[
        "EXHAUSTED", "DEPTH", "LIMIT", "TARGET_FOUND", "NODE_LIMIT", "QUERY_LIMIT", "TIME_LIMIT"
    ]

    @model_validator(mode="after")
    def _position(self) -> Self:
        if (self.next_before_created_at is None) != (self.next_before_request_id is None):
            raise ValueError("callback 탐색의 두 위치가 맞지 않습니다")
        if self.next_link_index is not None and self.request_id is None:
            raise ValueError("연결 위치에 callback 요청이 없습니다")
        if self.next_before_request_id is not None and self.request_id is not None:
            raise ValueError("서로 다른 callback 위치가 함께 있습니다")
        if self.has_more != (
            self.next_link_index is not None or self.next_before_request_id is not None
        ):
            raise ValueError("연결의 부분 상태와 위치가 맞지 않습니다")
        if self.has_more and self.stop_reason == "EXHAUSTED":
            raise ValueError("남은 연결을 소진으로 표시했습니다")
        return self
