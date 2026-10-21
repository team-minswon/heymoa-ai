"""회의 헤더와 연결 페이지의 재개 위치입니다."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, StrictBool, StrictStr, model_validator

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeTsid


def _instant(value: str) -> str:
    datetime.fromisoformat(value)
    return value


_InstantWire = Annotated[
    str,
    Field(
        strict=True,
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$",
    ),
    AfterValidator(_instant),
]


class _MeetingBody(ServerBody):
    note_id: KnowledgeTsid
    title: StrictStr
    started_at: _InstantWire


class MeetingQueryBody(ServerBody):
    meetings: list[_MeetingBody]
    has_more: StrictBool
    next_started_at: _InstantWire | None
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
    summary_request_id: KnowledgeTsid | None
    phase: Literal["RELATIONS", "SUMMARY", "LINKS"]
    next_link_index: Annotated[int, Field(strict=True, ge=0)] | None
    next_before_created_at: _InstantWire | None
    next_before_request_id: KnowledgeTsid | None
    meeting_links: list[dict[str, Any]]
    agenda_links: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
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
        if self.phase == "LINKS":
            if self.next_before_request_id is not None:
                raise ValueError("연결 페이지에 callback 탐색 위치가 있습니다")
            if self.next_link_index is not None and (
                self.request_id is None and self.summary_request_id is None
            ):
                raise ValueError("연결 위치에 선택한 원본 요청이 없습니다")
            if self.has_more != (self.next_link_index is not None):
                raise ValueError("연결의 부분 상태와 위치가 맞지 않습니다")
        elif self.next_link_index is not None or not self.has_more:
            raise ValueError("원본 탐색의 부분 상태와 위치가 맞지 않습니다")
        if self.has_more and self.stop_reason == "EXHAUSTED":
            raise ValueError("남은 연결을 소진으로 표시했습니다")
        return self
