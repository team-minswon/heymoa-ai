"""프로젝트의 회의 목록과 출발 회의의 연결 페이지 선언입니다."""

from typing import Literal, Self

from pydantic import Field, model_validator

from heymoa.application.policies.chat import MEETING_READS_BUNDLE
from heymoa.infrastructure.tools.heymoa.args import Id, WriteArgs
from heymoa.infrastructure.tools.heymoa.reads import ReadOp

__all__ = ["MEETINGS"]


class _MeetingsArgs(WriteArgs):
    project: str = Field(description="프로젝트 번호(P1)나 ID")
    limit: int | None = Field(default=None, ge=1)
    after_started_at: str | None = Field(default=None, description="이전 nextStartedAt")
    after_note_id: Id | None = Field(default=None, description="같은 페이지의 nextNoteId")

    @model_validator(mode="after")
    def _position(self) -> Self:
        if (self.after_started_at is None) != (self.after_note_id is None):
            raise ValueError("after_started_at과 after_note_id를 함께 지정합니다")
        return self


class _LinksArgs(WriteArgs):
    project: str = Field(description="프로젝트 번호(P1)나 ID")
    source_note: str = Field(description="연결이 나가는 출발 회의록의 N 번호나 ID")
    limit: int | None = Field(default=None, ge=1)
    request_id: Id | None = Field(default=None, description="직전 응답 requestId")
    summary_request_id: Id | None = Field(default=None, description="같은 응답 summaryRequestId")
    phase: Literal["RELATIONS", "SUMMARY", "LINKS"] | None = Field(
        default=None, description="직전 응답 phase. 처음 조회할 때만 생략합니다"
    )
    after_link_index: int | None = Field(default=None, ge=0, description="같은 응답 nextLinkIndex")
    before_created_at: str | None = Field(
        default=None, description="callback 예산 중단의 nextBeforeCreatedAt"
    )
    before_request_id: Id | None = Field(default=None, description="같은 응답 nextBeforeRequestId")

    @model_validator(mode="after")
    def _position(self) -> Self:
        if self.after_link_index and self.request_id is None and self.summary_request_id is None:
            raise ValueError("양수 after_link_index에는 선택한 원본 요청 ID가 필요합니다")
        if (self.before_created_at is None) != (self.before_request_id is None):
            raise ValueError("before_created_at과 before_request_id를 함께 지정합니다")
        if self.before_request_id is not None and (
            self.phase == "LINKS"
            or (self.phase in (None, "RELATIONS") and self.request_id is not None)
        ):
            raise ValueError("해당 단계에서 callback 탐색 위치를 함께 지정할 수 없습니다")
        return self


MEETINGS = (
    ReadOp(
        "workspace.project_meetings",
        "/internal/v2/projects/{project_id}/query/meetings",
        _MeetingsArgs,
        "프로젝트의 회의 헤더를 startedAt+noteId 순서로 한 페이지 읽습니다. 기간·최근 회의를 정하거나 "
        "연결 탐색의 출발 회의를 고를 때 씁니다. hasMore면 nextStartedAt과 nextNoteId를 함께 "
        "after_started_at·after_note_id로 이어 읽습니다. 헤더가 안건 소속 전체라는 뜻은 아닙니다. "
        "회의 ID를 이미 알면 목록을 다시 읽지 않습니다.",
        "meetings",
        "프로젝트 회의 목록 보기",
        MEETING_READS_BUNDLE,
    ),
    ReadOp(
        "workspace.meeting_outgoing_links",
        "/internal/v2/projects/{project_id}/query/meetings/{source_note_id}/links",
        _LinksArgs,
        "출발 회의에서 나가는 저장된 명제·안건 연결 한 페이지를 읽습니다. 전체 프로젝트 연결이나 이 회의로 "
        "들어오는 모든 연결이 아닙니다. 뒤 회의가 앞 결정을 바꿨는지 물으면 뒤 회의를 출발로 정합니다. "
        "반대로 이 회의를 바꾼 뒤 회의들을 물으면 프로젝트 목록에서 질문 범위의 출발 회의를 정해 필요한 "
        "outgoing을 순서대로 확인하거나 미확인으로 남깁니다. hasMore면 같은 응답의 phase·requestId·"
        "summaryRequestId를 유지하며 null인 ID는 생략합니다. RELATIONS/SUMMARY 탐색 중에는 "
        "nextBeforeCreatedAt+nextBeforeRequestId가 있으면 함께 보내고, 위치 없이 단계만 바뀌어도 그 phase로 "
        "이어 읽습니다. SUMMARY에서는 이미 고른 requestId와 탐색 위치를 함께 유지합니다. LINKS에서는 "
        "두 원본 ID·phase=LINKS·nextLinkIndex로 이어 읽으며 before 위치를 섞지 않습니다. "
        "빈 페이지나 LIMIT/QUERY_LIMIT/TIME_LIMIT/NODE_LIMIT를 연결 부재·전체 소진으로 말하지 않습니다. "
        "meetingLinks·agendaLinks·conflicts는 하나의 위치 순서입니다. 끝점은 callback이 지정한 정확한 "
        "원명제 판 또는 승인 항목입니다. 원명제와 승인 itemId를 바꾸어 읽지 않습니다. 이 raw outgoing에는 "
        "삭제 후 재연결 overlay가 포함되지 않습니다. 근거 sequence는 출발 회의 전사입니다. "
        "callbackQueries는 전체 SQL 수가 아닙니다. 필요한 답을 확보했으면 더 읽지 않습니다.",
        ("meetingLinks", "agendaLinks", "conflicts"),
        "회의 사이 명제와 안건 연결 보기",
        MEETING_READS_BUNDLE,
    ),
)
