"""승인 지식의 목록과 알려진 항목을 원본 페이지로 읽습니다."""

from typing import Literal, Self

from pydantic import Field, model_validator

from heymoa.infrastructure.tools.heymoa.args import Id, WriteArgs
from heymoa.infrastructure.tools.heymoa.reads import ReadOp

__all__ = ["KNOWLEDGE_READS"]


class _ProjectArgs(WriteArgs):
    project: str = Field(description="알려진 프로젝트 번호(P1)나 ID")
    approval_version: int | None = Field(
        default=None, ge=0, description="첫 응답의 approvalVersion. 이어 읽을 때 유지"
    )


class _KnowledgePageArgs(_ProjectArgs):
    current_only: bool | None = Field(default=None, description="기본 true. false는 이력도 포함")
    kind: (
        Literal[
            "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
        ]
        | None
    ) = None
    limit: int | None = Field(default=None, ge=1, description="이번 페이지 수. server 상한 이하")
    after_item_id: Id | None = Field(default=None, description="이전 nextItemId")

    @model_validator(mode="after")
    def _page_version(self) -> Self:
        if self.after_item_id is not None and self.approval_version is None:
            raise ValueError("목록 이어 읽기는 첫 응답의 approval_version을 유지합니다")
        return self


class _KnowledgeItemArgs(_ProjectArgs):
    item: str = Field(
        description="승인 항목 K 번호나 item.reference.itemId. 출처 검토 항목·원명제 ID와 구분"
    )
    revision: int | None = Field(
        default=None,
        ge=1,
        description="선택한 항목의 판. 승인 업무의 다른 명시판은 같은 raw itemId로 요청. 이어 읽을 때 유지",
    )
    after_relation_id: Id | None = Field(default=None, description="relations.nextAfterId")
    relation_limit: int | None = Field(default=None, ge=1)
    after_evidence_id: Id | None = Field(
        default=None, description="evidence.nextAfterId. segmentId 아님"
    )
    evidence_limit: int | None = Field(default=None, ge=1)
    after_source_item_id: Id | None = Field(default=None, description="origins.nextAfterId")
    source_limit: int | None = Field(default=None, ge=1)


KNOWLEDGE_READS = (
    ReadOp(
        "workspace.project_knowledge",
        "/internal/v2/projects/{project_id}/query/knowledge",
        _KnowledgePageArgs,
        "프로젝트의 승인 지식 목록을 종류·현재/이력 조건으로 한 페이지 읽습니다. hasMore면 같은 조건과 "
        "approvalVersion을 유지하고 nextItemId를 after_item_id로 이어 읽습니다. 전체 목록은 목록 끝까지만 "
        "읽으며 각 항목의 상세·근거까지 전부 읽지 않습니다. 알려진 항목은 workspace_project_item으로 읽습니다.",
        "items",
        "프로젝트 승인 항목 보기",
        "project.knowledge",
    ),
    ReadOp(
        "workspace.project_item",
        "/internal/v2/projects/{project_id}/query/knowledge/{item_id}",
        _KnowledgeItemArgs,
        "알려진 승인 항목의 내용·담당·상태와 관계·전사 근거·출처를 직접 읽습니다. K 번호는 선택한 "
        "approvalVersion과 revision을 사용합니다. 승인 업무의 명시한 과거 판은 같은 item.reference.itemId와 "
        "요청 revision으로 읽습니다. origins.sourceItemId는 회의 검토 항목 ID이며 승인 항목 ID로 바꿔 쓰지 "
        "않습니다. origins.noteId의 검토본은 오케스트레이터가 workspace_meeting_review로 확인하며, "
        "originalProposal은 그 회의의 원명제 조회에 사용합니다. origins의 판은 업무의 판과 별개입니다. "
        "raw ID의 이어 읽기는 응답의 "
        "approvalVersion과 item.reference.revision을 "
        "유지합니다. relations/evidence/origins는 각자 hasMore와 nextAfterId를 가진 별도 페이지입니다. "
        "필요한 페이지만 이어 읽고 segmentId를 근거 위치로 쓰지 않습니다. 화자·담당·출처의 수정자는 서로 다릅니다. "
        "실패·409 뒤 자동으로 최신 판을 다시 읽거나 확인 범위를 전체로 말하지 않습니다.",
        "",
        "승인 항목의 근거와 출처 읽기",
        "project.knowledge",
    ),
)
