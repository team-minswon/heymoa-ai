"""승인 지식과 회의 원본 명제의 부분 그래프 조회 선언입니다."""

from typing import Literal

from pydantic import Field

from heymoa.application.policies.chat import NOTE_READS_BUNDLE
from heymoa.infrastructure.tools.heymoa.args import Id, WriteArgs
from heymoa.infrastructure.tools.heymoa.reads import ReadOp

__all__ = ["GRAPHS"]


class _GraphArgs(WriteArgs):
    direction: Literal["OUTGOING", "INCOMING", "BOTH"] | None = None
    kinds: list[str] | None = Field(default=None, min_length=1, description="통과할 관계 종류")
    hops: int | None = Field(
        default=None, ge=1, description="이번 요청의 깊이. server 설정 상한 이하"
    )
    limit: int | None = Field(default=None, ge=1, description="이번 페이지의 관계 수")
    current_only: bool | None = Field(default=None, description="기본 true. 이력은 false")
    target_kind: (
        Literal[
            "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
        ]
        | None
    ) = Field(default=None, description="도달 후 결과 일치 조건. 중간 경로에는 미적용")
    stop_on_target: bool | None = Field(
        default=None, description="기본 true는 첫 목표 종료. 관련 목록 전체는 false"
    )


class _KnowledgeGraphArgs(_GraphArgs):
    project: str = Field(description="프로젝트 번호(P1)나 ID")
    items: list[str] = Field(
        min_length=1, description="출발 K 번호나 ID 배열. continuation은 itemIds 전부"
    )
    approval_version: int | None = Field(
        default=None, ge=0, description="K 번호의 승인 판 또는 첫 응답 approvalVersion 유지"
    )
    after_relation_id: Id | None = Field(
        default=None, description="continuation.afterRelationId. null은 생략"
    )
    target_items: list[str] | None = Field(
        default=None, min_length=1, description="도달 후 일치할 K 번호나 ID. DB 이웃 필터 아님"
    )
    target_status: Literal["OPEN", "COMPLETED", "CANCELLED"] | None = None
    target_assignee: str | None = Field(default=None, description="목표 업무의 me·none·userId")
    target_due_before: str | None = None
    target_due_missing: bool | None = None
    target_overdue: bool | None = None


class _ProposalGraphArgs(_GraphArgs):
    note: str = Field(description="회의록 번호(N1)나 ID")
    proposals: list[str] = Field(
        min_length=1, description="출발 D 번호나 ID 배열. continuation은 proposalIds 전부"
    )
    target_proposals: list[str] | None = Field(
        default=None, min_length=1, description="도달 후 일치할 D 번호나 ID"
    )
    after_sequence: int | None = Field(
        default=None,
        ge=0,
        description="continuation.afterSequence. 전사 순번과 다른 관계 원장 위치",
    )


GRAPHS = (
    ReadOp(
        "workspace.knowledge_relations",
        "/internal/v2/projects/{project_id}/query/knowledge-relations",
        _KnowledgeGraphArgs,
        "승인 항목 사이의 관계와 경로를 여러 단계까지 한 페이지 읽습니다. 관계·변경 이유·이력을 물었을 때 씁니다. "
        "출발·대상 ID가 모두 주어진 특정 대상의 선정 이유는 items=대상, direction=INCOMING, hops=1, "
        "target_items=원래 출발로 직접 관계부터 확인할 수 있습니다. 원래 source→target과 이유가 맞으면 멈춥니다. "
        "일치가 없어도 다중 홉 부재는 아니며, 명시된 다중 홉·전체 관계·첫 페이지 요청을 이 조회로 대체하지 않습니다. "
        "direction/kinds/current_only는 경로 조건이고 target_*은 도달 후 목표 판정입니다. 목표 조건을 중간 경로에 "
        "적용하지 않으며 의미 순위나 DB LIMIT 전 후보 거르기가 아닙니다. 전체 관련 목록은 stop_on_target=false로 "
        "읽습니다. truncated면 필요한 범위의 continuations를 모두 확인하거나 미확인으로 남깁니다. 각 continuation의 "
        "itemIds 전부·afterRelationId·remainingHops를 items·after_relation_id·hops로 같은 필터와 approvalVersion에 "
        "보냅니다. hopOffset은 이전 offset에 누적하고 relation.hop을 더해 원래 경로 깊이를 보존합니다. "
        "마지막 홉 잔여도 remainingHops=1이며 0을 1로 보정하지 않습니다. DEPTH는 요청 깊이까지만 소진한 것이고 "
        "TARGET_FOUND는 첫 목표 확인입니다. relationQueries는 전체 SQL 수가 아닙니다. 답을 확보하면 더 조회하지 않습니다.",
        "relations",
        "승인 항목 사이 관계 읽기",
        "project.knowledge",
    ),
    ReadOp(
        "workspace.proposal_relations",
        "/internal/v2/notes/{note_id}/query/proposal-relations",
        _ProposalGraphArgs,
        "회의 안건·보고·인사이트·결정·할 일 등 원본 명제 사이의 관계를 여러 단계까지 한 페이지 읽습니다. "
        "종류가 다르더라도 중간 경로를 유지하며 target_*은 도달 후 일치 조건입니다. 전체 관련 목록은 "
        "stop_on_target=false로 읽습니다. truncated면 필요한 모든 continuation의 proposalIds·afterSequence·remainingHops를 "
        "proposals·after_sequence·hops로 같은 조건에 이어 읽습니다. hopOffset을 누적하고 relation.hop을 더해 경로를 "
        "보존합니다. remainingHops=0을 1로 바꾸지 않습니다. 판정 당시 source/target의 revision과 현재 명제 판을 "
        "혼동하지 않습니다. DEPTH/TARGET_FOUND/제한 중단은 전체 소진과 다르며, 원문·안건 소속은 알려진 명제를 "
        "workspace_note_proposal로 직접 읽습니다. 값만 물었고 답을 확보했으면 관계를 조회하지 않습니다.",
        "relations",
        "회의 요약 항목 사이 관계 읽기",
        NOTE_READS_BUNDLE,
    ),
)
