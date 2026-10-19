"""heymoa 안의 읽기 도구입니다. workspace 탐색 agent 가 질문에 답하려고, heymoa provider 가 쓸 대상의 id 를 찾으려고
같이 씁니다. 읽기 전용이라 승인이 없습니다.

회의록·프로젝트는 대화의 번호(`N1`·`P1`)나 id 로 받습니다. 결과는 server 가 준 모양을 줄인 JSON 이고, id 가 그대로
실려 쓰기 도구의 인자로 이어집니다.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.chat import WORKSPACE_READS_BUNDLE as READS_BUNDLE
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.server.agent_api import AgentApiError, AgentApiFailure
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa.args import TSID, WriteArgs
from heymoa.infrastructure.tools.heymoa.graph_refs import (
    graph_labels,
    graph_metadata_fits,
    graph_selection,
)
from heymoa.infrastructure.tools.heymoa.knowledge_refs import knowledge_labels, knowledge_selection
from heymoa.infrastructure.tools.heymoa.meeting_refs import meeting_labels
from heymoa.infrastructure.tools.heymoa.writes import FAILURES
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import to_one_line

__all__ = ["READS", "READS_BUNDLE", "ReadOp", "build_read", "summarize_read"]

_TSID = re.compile(TSID)

NO_SERVER = "heymoa 읽기를 이 환경에서 쓸 수 없습니다."
UNKNOWN_REFERENCE = (
    "그 번호의 회의록·프로젝트·항목을 찾지 못했거나 선택한 소속·판·페이지 위치가 맞지 않습니다. "
    "지도에 있는 번호나 해당 대상의 id를 씁니다."
)

_READ_FAILURES = {
    **FAILURES,
    AgentApiFailure.UNAVAILABLE: "자료를 읽지 못했습니다. 부재로 판단하지 말고 확인한 범위와 실패한 범위를 구분합니다.",
    AgentApiFailure.INVALID_RESPONSE: "server 응답을 읽지 못했습니다. 확인한 자료로 사용하지 말고 조회 실패라고 알립니다.",
    AgentApiFailure.SCOPE_DENIED: "이 대화의 권한이나 선택 범위 밖이라 조회하지 못했습니다. 확인하지 못한 범위로 알립니다.",
    AgentApiFailure.NOT_FOUND: "요청한 대상을 찾지 못했습니다. 다른 자료까지 없다고 판단하지 않습니다.",
    AgentApiFailure.REFUSED: "요청한 판이나 상태로 조회할 수 없어 server가 거절했습니다. 다른 판을 섞지 말고 그 이유를 알립니다.",
}


class _NoteArgs(WriteArgs):
    note: str = Field(description='회의록 번호나 id. 예: "N1"')


class _ProjectArgs(WriteArgs):
    project: str = Field(description='프로젝트 번호나 id. 예: "P1"')


class _NoArgs(WriteArgs):
    pass


class _TaskSearchArgs(WriteArgs):
    model_config = ConfigDict(extra="forbid")

    project: str | None = Field(default=None, description="이 프로젝트의 할 일만. 번호나 id")
    status: Literal["OPEN", "COMPLETED", "CANCELLED"] | None = None
    assignee: str | None = Field(
        default=None, description='"none"(담당 없음), "me"(요청자), 또는 멤버 userId'
    )
    due_before: str | None = Field(default=None, description="이 날짜 전 기한. 예: 2026-10-31")
    due_missing: bool | None = Field(default=None, description="true 면 기한이 없는 것만")
    overdue: bool | None = Field(default=None, description="true 면 기한이 지난 것만")
    limit: int | None = Field(
        default=None, ge=1, description="한 페이지에 받을 수. 생략하면 server 기본값"
    )
    after_task_id: str | None = Field(
        default=None, pattern=TSID, description="다음 페이지의 nextTaskId. 처음 조회할 때는 생략"
    )
    after_due: str | None = Field(
        default=None,
        description="같은 페이지의 nextDue. null이면 생략하며 after_task_id와 함께 사용",
    )


@dataclass(frozen=True, slots=True)
class ReadOp:
    name: str
    path: str
    args: type[BaseModel]
    description: str
    rows: str | tuple[str, ...]
    """결과에서 셀 목록 칸입니다. 여러 칸은 합하고 비우면 세지 않습니다."""
    label: str
    """단계 줄 한 줄입니다."""
    bundle: str = READS_BUNDLE


READS: tuple[ReadOp, ...] = (
    ReadOp(
        "workspace.search_tasks",
        "/internal/v2/workspaces/{workspace_id}/query/tasks",
        _TaskSearchArgs,
        "워크스페이스의 할 일을 담당·기한·상태·프로젝트로 찾습니다. 「내 할 일」, 「담당 없는 할 일」, "
        "「기한 지난 할 일」 같은 질문에 씁니다. tasks는 한 페이지이고 totalCount는 현재 조건의 전체 수입니다. "
        "counts는 status를 제외한 조건의 상태별 수입니다. 전체 목록을 요청했고 hasMore가 true면 같은 필터·limit에 "
        "nextTaskId를 after_task_id로, nextDue가 있으면 after_due로 보내 이어 읽습니다. "
        "개수만 물었으면 목록을 전부 읽지 않습니다.",
        "tasks",
        "할 일 찾기",
    ),
    ReadOp(
        "workspace.note_tidy_status",
        "/internal/v1/notes/{note_id}/tidy-status",
        _NoteArgs,
        "회의록의 정리 현황(이름 없는 화자 수, 담당·기한이 빈 검토 항목, 남은 항목 수)을 읽습니다.",
        "",
        "회의 정리 현황 보기",
    ),
    ReadOp(
        "workspace.members",
        "/internal/v1/workspaces/{workspace_id}/members",
        _NoArgs,
        "워크스페이스 멤버(이름·userId·역할)를 읽습니다. 담당을 사람 이름으로 정할 때 userId 를 찾습니다.",
        "members",
        "멤버 보기",
    ),
    ReadOp(
        "workspace.guests",
        "/internal/v1/workspaces/{workspace_id}/guests",
        _NoArgs,
        "워크스페이스의 계정 없는 손님(이름·guestId)을 읽습니다.",
        "guests",
        "손님 보기",
    ),
    ReadOp(
        "workspace.projects",
        "/internal/v1/workspaces/{workspace_id}/projects",
        _NoArgs,
        "워크스페이스의 프로젝트(이름·projectId)를 읽습니다.",
        "projects",
        "프로젝트 보기",
    ),
    ReadOp(
        "workspace.project_tasks",
        "/internal/v1/workspaces/{workspace_id}/projects/{project_id}/tasks",
        _ProjectArgs,
        "프로젝트 하나의 할 일 전부(내용·기한·담당·상태·taskId)를 읽습니다.",
        "tasks",
        "프로젝트 할 일 보기",
    ),
    ReadOp(
        "workspace.meeting_review",
        "/internal/v1/notes/{note_id}/meeting-review",
        _NoteArgs,
        "회의록의 검토본 항목(종류·내용·기한·담당·포함 여부·itemId)을 읽습니다.",
        "items",
        "회의 검토본 보기",
    ),
    ReadOp(
        "workspace.meeting_review_summary",
        "/internal/v1/notes/{note_id}/meeting-review/summary",
        _NoteArgs,
        "회의록의 검토 요약(한 줄 요지·주제별 정리)을 읽습니다. 「이 회의 요약」 같은 질문에 씁니다.",
        "",
        "회의 검토 요약 보기",
    ),
    ReadOp(
        "workspace.note",
        "/internal/v1/notes/{note_id}",
        _NoteArgs,
        "회의록 하나의 제목·회의 상태·프로젝트·참석자(이름·userId·guestId)를 읽습니다.",
        "",
        "회의록 정보 보기",
    ),
)


def build_read(op: ReadOp, deps: ToolDeps, max_chars: int) -> BaseTool:
    async def run(runtime: ToolRuntime[AgentContext], **given: Any) -> tuple[str, ToolResult]:
        if deps.heymoa is None:
            return failed_with(NO_SERVER)
        context = runtime.context
        args = op.args.model_validate(given).model_dump(exclude={"runtime"}, exclude_none=True)
        ids, params = _split(args, context)
        if ids is None:
            return failed_with(UNKNOWN_REFERENCE)
        for field, param in (
            ("project_id", "projectId"),
            ("note_id", "noteId"),
            ("proposal_id", "proposalId"),
            ("agenda_id", "agendaId"),
        ):
            if field in ids and f"{{{field}}}" not in op.path:
                params[param] = ids.pop(field)
        try:
            data = await context.read(deps.heymoa.read(op.path, context.turn, ids, **params))
            if op.path.endswith(("/knowledge-relations", "/proposal-relations")):
                data = graph_labels(data, ids, context.references)
                if not graph_metadata_fits(data, max_chars):
                    return failed_with(
                        "그래프의 이어읽기 위치와 부분 일치 목록이 출력 예산을 넘습니다. "
                        "이 페이지를 확인한 결과로 사용하지 않습니다. 같은 시작·필터·페이지 위치에서 "
                        "limit을 줄여 요청을 고치거나 미확인 범위로 보고합니다."
                    )
            elif "/query/knowledge" in op.path:
                data = knowledge_labels(
                    data, ids["project_id"], context.references, ids.get("item_id")
                )
            elif "/query/meetings" in op.path:
                data = meeting_labels(data, context.references, ids.get("source_note_id"))
        except AgentApiError as error:
            return failed_with(_READ_FAILURES[error.failure], detail=error.detail)
        found = _count_rows(data, op.rows)
        if "/query/" in op.path and isinstance(data, Mapping):
            data = _page_metadata_first(data)
        return succeeded_with(json.dumps(data, ensure_ascii=False), found=found)

    return StructuredTool.from_function(
        coroutine=run,
        name=op.name.replace(".", "_"),
        description=op.description,
        args_schema=op.args,
        response_format="content_and_artifact",
    )


def _count_rows(data: Any, keys: str | tuple[str, ...]) -> int | None:
    if not keys or not isinstance(data, Mapping):
        return None
    count = 0
    for key in (keys,) if isinstance(keys, str) else keys:
        rows = data.get(key)
        if not isinstance(rows, list):
            return None
        count += len(rows)
    return count


def _page_metadata_first(data: Mapping[str, Any]) -> dict[str, Any]:
    """다음 위치와 선택판이 긴 본문 뒤에서 잘리지 않게 앞에 싣습니다."""
    proposal = data.get("proposal")
    if isinstance(proposal, dict):
        data = dict(data) | {
            "proposal": {k: proposal[k] for k in ("proposalId", "revision") if k in proposal}
            | proposal
        }
    positions = {
        key: {k: v for k, v in page.items() if k != "items"}
        for key in ("relations", "evidence", "origins")
        if isinstance(page := data.get(key), dict)
    }
    return (
        ({"pagePositions": positions} if positions else {})
        | {k: v for k, v in data.items() if not isinstance(v, dict | list)}
        | {
            k: data[k]
            for k in ("continuations", "matchedItemIds", "matchedProposalIds")
            if k in data
        }
        | {k: data[k] for k in ("references",) if k in data}
        | {k: v for k, v in data.items() if isinstance(v, dict)}
        | {k: v for k, v in data.items() if isinstance(v, list)}
    )


_PARAMS = {
    "status": "status",
    "assignee": "assignee",
    "due_before": "dueBefore",
    "due_missing": "dueMissing",
    "overdue": "overdue",
    "limit": "limit",
    "after_task_id": "afterTaskId",
    "after_due": "afterDue",
    "current_only": "currentOnly",
    "kind": "kind",
    "agenda_id": "agendaId",
    "after_agenda_id": "afterAgendaId",
    "after_proposal_id": "afterProposalId",
    "after_revision": "afterRevision",
    "revision": "revision",
    "after_citation_id": "afterCitationId",
    "evidence_limit": "evidenceLimit",
    "agenda_limit": "agendaLimit",
    "after_sequence": "afterSequence",
    "through_sequence": "throughSequence",
    "approval_version": "approvalVersion",
    "after_item_id": "afterItemId",
    "after_relation_id": "afterRelationId",
    "relation_limit": "relationLimit",
    "after_evidence_id": "afterEvidenceId",
    "after_source_item_id": "afterSourceItemId",
    "source_limit": "sourceLimit",
    "direction": "direction",
    "kinds": "kinds",
    "hops": "hops",
    "target_kind": "targetKind",
    "stop_on_target": "stopOnTarget",
    "target_status": "targetStatus",
    "target_assignee": "targetAssignee",
    "target_due_before": "targetDueBefore",
    "target_due_missing": "targetDueMissing",
    "target_overdue": "targetOverdue",
    "after_started_at": "afterStartedAt",
    "after_note_id": "afterNoteId",
    "request_id": "requestId",
    "after_link_index": "afterLinkIndex",
    "before_created_at": "beforeCreatedAt",
    "before_request_id": "beforeRequestId",
}


def _split(
    args: Mapping[str, Any], context: AgentContext
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """경로 자리(번호를 id 로 푼 것)와 쿼리로 가릅니다. 이 대화에 없는 번호면 경로 자리가 `None` 입니다."""
    params: dict[str, Any] = {key: args[name] for name, key in _PARAMS.items() if name in args}
    ids: dict[str, Any] = {}
    for name, field, table in (
        ("note", "note_id", context.references.notes),
        ("source_note", "source_note_id", context.references.notes),
        ("project", "project_id", context.references.projects),
    ):
        if name not in args:
            continue
        given = str(args[name]).strip()
        resolved = table.item_at(given)
        if resolved is None and not _TSID.match(given):
            return None, params
        ids[field] = resolved or given
    if "agenda_id" in args:
        ids["agenda_id"] = args["agenda_id"]
        params.pop("agendaId", None)
    if "proposal" in args:
        proposal_id = _proposal_id(args["proposal"], ids.get("note_id"), context.references)
        if proposal_id is None:
            return None, params
        ids["proposal_id"] = proposal_id
    if not knowledge_selection(args, ids, params, context.references):
        return None, params
    if not graph_selection(args, ids, params, context.references):
        return None, params
    return ids, params


def _proposal_id(given: str, note_id: str | None, references: ChatReferences) -> str | None:
    proposal = references.proposals.item_at(given)
    if proposal is not None:
        return proposal.proposal_id if note_id == proposal.note_id else None
    return given if _TSID.fullmatch(given) else None


def summarize_read(op: ReadOp) -> Any:
    """번호표 없이 부를 때의 단계 줄입니다. 인자는 번호나 id 라 사람 말이 아니어서 싣지 않습니다."""
    return lambda _args: op.label


def describe_read(op: ReadOp) -> Any:
    """단계 줄에 대상의 이름을 붙입니다(「할 일 찾기 · 멘토링」). 이름을 모르는 번호·id 는 뺍니다."""

    def card(args: Mapping[str, Any], references: ChatReferences) -> str:
        given = to_one_line(args.get("note") or args.get("source_note") or args.get("project"))
        name = references.names.get(given) if given else None
        return f"{op.label} · {name}" if name else op.label

    return card
