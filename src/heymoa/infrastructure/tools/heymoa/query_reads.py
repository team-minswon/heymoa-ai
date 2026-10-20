"""회의의 안건·명제·전사를 부분 조회하는 도구 선언입니다."""

from typing import Literal, Self

from pydantic import Field, model_validator

from heymoa.application.policies.chat import NOTE_READS_BUNDLE
from heymoa.infrastructure.tools.heymoa.args import Id, WriteArgs
from heymoa.infrastructure.tools.heymoa.reads import ReadOp

__all__ = ["QUERIES"]


class _NoteArgs(WriteArgs):
    note: str = Field(description="알려진 회의록 번호(N1)나 ID")


class _PageArgs(_NoteArgs):
    limit: int | None = Field(default=None, ge=1, description="이번 페이지 수. server 상한 이하")


class _AgendaPageArgs(_PageArgs):
    proposal: str | None = Field(default=None, description="이 명제가 속한 안건만. D 번호나 ID")
    after_agenda_id: Id | None = Field(default=None, description="이전 nextAgendaId")


class _AgendaArgs(_NoteArgs):
    agenda_id: Id = Field(description="알려진 안건 ID. 목록 재검색 없이 직접 읽습니다")


class _ProposalPageArgs(_PageArgs):
    current_only: bool | None = Field(default=None, description="기본 true. false는 지난 판도 포함")
    kind: (
        Literal[
            "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
        ]
        | None
    ) = None
    status: Literal["OPEN", "CLOSED"] | None = Field(
        default=None, description="명제 상태이며 업무의 OPEN/COMPLETED와 다릅니다"
    )
    agenda_id: Id | None = Field(default=None, description="이 안건의 현재 소속 명제만")
    after_proposal_id: Id | None = Field(default=None, description="이전 nextProposalId")
    after_revision: int | None = Field(default=None, ge=1, description="같은 페이지의 nextRevision")

    @model_validator(mode="after")
    def _page_position(self) -> Self:
        if (self.after_proposal_id is None) != (self.after_revision is None):
            raise ValueError("after_proposal_id와 after_revision을 함께 지정합니다")
        return self


class _ProposalArgs(_NoteArgs):
    proposal: str = Field(description="알려진 명제의 D 번호나 ID")
    revision: int | None = Field(
        default=None, ge=1, description="생략하면 최신 판. 이어 읽을 때 유지"
    )
    after_citation_id: Id | None = Field(default=None, description="이전 nextCitationId")
    evidence_limit: int | None = Field(default=None, ge=1, description="이번 인용 페이지 수")
    after_agenda_id: Id | None = Field(
        default=None, description="이전 nextAgendaId. 인용과 별개 위치"
    )
    agenda_limit: int | None = Field(default=None, ge=1, description="이번 소속 안건 페이지 수")

    @model_validator(mode="after")
    def _citation_revision(self) -> Self:
        if self.after_citation_id is not None and self.revision is None:
            raise ValueError("인용 이어 읽기는 선택한 revision을 유지합니다")
        return self


class _TranscriptArgs(_PageArgs):
    after_sequence: int | None = Field(default=None, ge=0, description="이전 nextAfterSequence")
    through_sequence: int | None = Field(
        default=None, ge=0, description="첫 응답의 throughSequence 유지"
    )

    @model_validator(mode="after")
    def _transcript_boundary(self) -> Self:
        if self.after_sequence and self.through_sequence is None:
            raise ValueError("전사 이어 읽기는 첫 응답의 through_sequence를 유지합니다")
        return self


QUERIES = (
    ReadOp(
        "workspace.note_agendas",
        "/internal/v2/notes/{note_id}/query/agendas",
        _AgendaPageArgs,
        "알려진 회의의 안건 제목·저장 요약을 한 페이지 읽습니다. 안건별 요약을 요청했거나 저장된 회의 "
        "요약에 필요한 내용이 없을 때 씁니다. 저장 요약만 읽으라는 요청에는 쓰지 않습니다. "
        "요청한 답을 확보했으면 멈추고, 전체 안건을 요청했고 hasMore면 같은 조건에 "
        "nextAgendaId를 after_agenda_id로 이어 읽습니다. "
        "proposal을 주면 그 명제가 속한 안건만 찾습니다.",
        "agendas",
        "회의 안건 보기",
        NOTE_READS_BUNDLE,
    ),
    ReadOp(
        "workspace.note_agenda",
        "/internal/v2/notes/{note_id}/query/agendas/{agenda_id}",
        _AgendaArgs,
        "알려진 안건 ID의 제목·저장 요약·완료 여부를 직접 읽습니다. ID를 알면 목록을 다시 조회하지 않습니다.",
        "",
        "회의 안건 읽기",
        NOTE_READS_BUNDLE,
    ),
    ReadOp(
        "workspace.note_proposals",
        "/internal/v2/notes/{note_id}/query/proposals",
        _ProposalPageArgs,
        "알려진 회의/안건의 원본 명제를 종류·상태·현재/과거 판으로 좁혀 한 페이지 읽습니다. "
        "보고·인사이트·결정·할 일은 kind로 구분합니다. hasMore면 같은 조건·limit에 "
        "nextProposalId와 nextRevision을 after_proposal_id와 after_revision으로 함께 이어 읽습니다. "
        "알려진 명제는 workspace_note_proposal로 바로 읽습니다.",
        "proposals",
        "회의 요약 항목 보기",
        NOTE_READS_BUNDLE,
    ),
    ReadOp(
        "workspace.note_proposal",
        "/internal/v2/notes/{note_id}/query/proposals/{proposal_id}",
        _ProposalArgs,
        "알려진 원본 명제 한 판과 원문 인용·소속 안건 페이지를 직접 읽습니다. 전사/명제 피드 전건은 "
        "읽지 않습니다. hasMoreEvidence면 같은 revision과 nextCitationId로, hasMoreAgendas면 "
        "nextAgendaId로 각각 이어 읽습니다. 인용의 화자는 담당·수정자와 다릅니다. 요청한 답을 확보했으면 "
        "이력·관계를 더 읽지 않습니다.",
        "citations",
        "회의 요약의 근거 읽기",
        NOTE_READS_BUNDLE,
    ),
    ReadOp(
        "workspace.note_transcript",
        "/internal/v2/notes/{note_id}/query/transcript",
        _TranscriptArgs,
        "알려진 회의의 원문 전사 한 페이지를 읽습니다. 일반 회의 요약에는 먼저 저장 요약/안건을 읽고, "
        "사용자가 전사 전건을 요청하거나 원문 확인 범위가 분명할 때 씁니다. 첫 응답의 throughSequence를 "
        "고정하고 hasMore면 nextAfterSequence를 after_sequence로 이어 읽습니다. 중간 실패/미조회/잘린 "
        "본문이 있으면 전건을 확인했다고 말하지 않습니다. meetingEnded=false면 끝난 회의 전건도 아닙니다.",
        "segments",
        "회의 스크립트 읽기",
        NOTE_READS_BUNDLE,
    ),
)
