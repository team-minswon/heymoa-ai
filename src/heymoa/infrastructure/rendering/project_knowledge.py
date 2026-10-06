"""승인 지식을 모델이 읽는 텍스트로 옮깁니다. id 는 안 보이고 번호표(`K`·`R`·`E`)만 보입니다.

항목의 revision 과 프로젝트의 approval_version 은 도구가 서버에 다시 물을 때 필요한 값이지
모델이 판단할 값이 아니라 `KnowledgeHandle` 에 숨깁니다. 모델은 번호만 옮깁니다.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from itertools import accumulate

from heymoa.application.dto.assignee import PersonAssigneeDto, ProjectAssignee
from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_analysis.summary import ApprovedSourceDto, DescriptionSourceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntriesDto,
    KnowledgeItemDto,
    KnowledgeItemsDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelationDto,
)
from heymoa.application.services.chat.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.observability.project_knowledge import record_clipped
from heymoa.infrastructure.rendering.notes import project_label
from heymoa.infrastructure.rendering.project_assignee import render_due, render_project_assignee

__all__ = [
    "EMPTY_KNOWLEDGE",
    "HEADLINES_NOTE",
    "failure_text",
    "headlines",
    "index",
    "index_unavailable",
    "render_item",
    "render_items",
    "render_line",
    "render_summary",
    "tasks",
    "tasks_unavailable",
]

EMPTY_KNOWLEDGE = "(승인된 항목이 아직 없습니다)"
EMPTY_TASKS = "(할 일이 없습니다)"
HEADLINES_NOTE = (
    "(색인입니다. 승인 항목·할 일의 내용은 앞부분만 실었습니다. "
    "전문과 근거는 project_knowledge_read 에 item 을 주어 읽습니다)"
)

_FAILURE_TEXT = {
    KnowledgeReadFailure.ACCESS_DENIED: "이 프로젝트의 승인 지식을 읽을 권한이 없습니다. 다시 부르지 않습니다.",
    KnowledgeReadFailure.CONFLICT: "승인 버전이 바뀌었습니다. 이전 페이지를 버리고 after 없이 처음부터 읽습니다.",
    KnowledgeReadFailure.GRAPH_TOO_LARGE: "탐색 결과가 너무 큽니다. depth 나 시작 항목을 줄여 다시 읽습니다.",
    KnowledgeReadFailure.INPUT_TOO_LARGE: "요청이 서버 상한을 넘었습니다. 범위를 줄여 다시 읽습니다.",
    KnowledgeReadFailure.INVALID_REQUEST: "요청 인자가 올바르지 않습니다. 번호와 페이지 인자를 고쳐 다시 부릅니다.",
    KnowledgeReadFailure.INVALID_RESPONSE: "서버 응답이 계약과 달라 읽지 못했습니다. 다시 불러도 같으니 확인하지 못했다고 밝힙니다.",
    KnowledgeReadFailure.ITEM_TOO_LARGE: "결과가 너무 큽니다. limit 을 줄여 다시 읽습니다.",
    KnowledgeReadFailure.NOT_FOUND: "요청한 항목이나 프로젝트가 없습니다. 다시 부르지 않습니다.",
    KnowledgeReadFailure.PROJECT_NOT_SELECTED: "선택 프로젝트가 아닙니다. 「선택 프로젝트」 번호로만 읽을 수 있습니다.",
    KnowledgeReadFailure.SUMMARY_TOO_LARGE: "요약이 너무 커서 실을 수 없습니다. 다시 불러도 같으니 승인 항목 목록으로 답합니다.",
    KnowledgeReadFailure.UNAVAILABLE: "서버가 응답하지 않아 읽지 못했습니다. 한 번 더 부르고, 그래도 안 되면 확인하지 못했다고 밝힙니다.",
}


def failure_text(code: KnowledgeReadFailure) -> str:
    """모델에게 주는 실패 문장입니다. 도구 결과와 근거 절이 같은 문장으로 무엇을 할지 알립니다."""
    return f"{code}: {_FAILURE_TEXT[code]}"


def index(
    project_id: str,
    value: KnowledgeItemsDto,
    references: ChatReferences,
    *,
    without_tasks: bool = False,
) -> str:
    """선택 프로젝트의 현재 승인 항목을 한 줄씩 싣습니다. 턴 앞에 코드가 넣는 근거입니다.

    `without_tasks` 는 할 일이 「할 일」 절에 따로 실릴 때 두 번 싣지 않으려는 것입니다.
    """
    shown = [
        item
        for item in value.page.items
        if not (without_tasks and item.kind is ProposalKind.ACTION_ITEM)
    ]
    empty = (
        EMPTY_KNOWLEDGE if not value.page.items else "(할 일만 있습니다. 「할 일」 절에 있습니다)"
    )
    return _listing(project_id, "승인 항목", value, shown, empty, references)


def headlines(value: KnowledgeItemsDto, chars: int) -> KnowledgeItemsDto:
    """항목 내용을 앞 `chars` 자로 자른 사본입니다. 턴 지도가 [index]·[tasks] 에 넘깁니다.

    번호·종류·담당·기한·상태는 그대로 두어 두 근거 방식이 같은 줄 모양과 번호를 씁니다.
    """
    items = tuple(
        replace(item, content=item.content[:chars] + "…") if len(item.content) > chars else item
        for item in value.page.items
    )
    return replace(value, page=replace(value.page, items=items))


def tasks(project_id: str, value: KnowledgeItemsDto, references: ChatReferences) -> str:
    """선택 프로젝트의 할 일을 진행 중·완료·취소 순으로 싣습니다. 섞인 목록이 와도 할 일만 남깁니다."""
    found = sorted(
        (item for item in value.page.items if item.kind is ProposalKind.ACTION_ITEM),
        key=lambda item: (
            _STATUS_ORDER[item.task_status] if item.task_status else len(_STATUS_ORDER)
        ),
    )
    return _listing(project_id, "할 일", value, found, EMPTY_TASKS, references)


def tasks_unavailable(
    project_id: str, code: KnowledgeReadFailure, references: ChatReferences
) -> str:
    return f"{_heading(project_id, '할 일', references)}\n(읽지 못했습니다: {failure_text(code)})"


def _listing(
    project_id: str,
    what: str,
    value: KnowledgeItemsDto,
    shown: Sequence[ApprovedItemDto],
    empty: str,
    references: ChatReferences,
) -> str:
    lines = [
        render_line(item, project_id, value.approval_version, references) for item in shown
    ] or [empty]
    if value.page.more and value.page.items:
        # 이어 읽을 자리는 보인 줄이 아니라 서버 페이지의 마지막입니다. 정렬·거름과 무관합니다.
        # 목록 끝에 두면 모델이 지나쳐 없다고 답해서 절 머리에 둡니다.
        last = _label(
            value.page.items[-1].reference, project_id, value.approval_version, references
        )
        lines.insert(
            0,
            f"(일부입니다 — 앞 {len(value.page.items)}개만 읽었고 더 있습니다. "
            "여기 없다고 없는 것이 아니니, 찾는 것이 없으면 project_knowledge_read 에 "
            f"project={references.projects.label_of(project_id)}, after={last} 로 이어 읽습니다)",
        )
    return f"{_heading(project_id, what, references)}\n" + "\n".join(lines)


def _heading(project_id: str, what: str, references: ChatReferences) -> str:
    return f"# 선택 프로젝트 {project_label(project_id, references)} 의 {what}"


def render_line(
    item: ApprovedItemDto, project_id: str, approval_version: int, references: ChatReferences
) -> str:
    """승인 항목 한 줄입니다. 색인과 탐색 결과가 같은 줄 모양을 씁니다."""
    line = (
        f"- [{_label(item.reference, project_id, approval_version, references)}] "
        f"[{item.kind}] {item.content}"
    )
    details = [
        f"담당 {_assignee_name(item.assignee)}" if item.assignee else None,
        f"기한 {render_due(item.due)}" if item.due else None,
        _STATUS_TEXT[item.task_status] if item.task_status else None,
    ]
    shown = ", ".join(each for each in details if each)
    return f"{line} ({shown})" if shown else line


def _assignee_name(assignee: ProjectAssignee) -> str:
    if isinstance(assignee, PersonAssigneeDto):
        return assignee.name
    return f"화자 {assignee.label}"


# server `GetInternalNoteContextService` 가 회의록 경로에 쓰는 표기와 같습니다.
_STATUS_TEXT = {
    TaskStatus.OPEN: "진행 중",
    TaskStatus.COMPLETED: "완료",
    TaskStatus.CANCELLED: "취소",
}
_STATUS_ORDER = {status: order for order, status in enumerate(_STATUS_TEXT)}


def index_unavailable(
    project_id: str, code: KnowledgeReadFailure, references: ChatReferences
) -> str:
    """읽기 실패를 빈 목록으로 숨기지 않습니다. 모델이 '없다' 와 '못 읽었다' 를 가르게 합니다."""
    return (
        f"{_heading(project_id, '승인 항목', references)}\n(읽지 못했습니다: {failure_text(code)})"
    )


def render_items(
    value: KnowledgeItemsDto, project_id: str, limit: int, references: ChatReferences
) -> str:
    """`limit` 안에 드는 만큼 앞에서부터 싣습니다. 하나도 못 실으면 실패입니다.

    항목마다 한 번 렌더해 길이를 누적하고, 실을 수가 정해지면 그만큼만 다시 엮습니다. 번호는 첫 렌더에서
    페이지 순서로 매깁니다.
    """
    version = value.approval_version

    def render(item: ApprovedItemDto) -> dict[str, object]:
        return _render_unit(item, project_id, version, references)

    def label(item: ApprovedItemDto) -> str:
        return _label(item.reference, project_id, version, references)

    items = value.page.items
    lengths = list(accumulate((len(_json(render(item))) for item in items), initial=0))
    for count in range(len(items), 0 if items else -1, -1):
        has_more = count < len(items) or value.page.more
        tail = {
            "has_more": has_more,
            "next_after": label(items[count - 1]) if has_more and count else None,
        }
        # `{"items":{"items":[항목,…],"has_more":…,"next_after":…}}` 의 길이입니다.
        size = len('{"items":{"items":[]}') + lengths[count] + max(count - 1, 0) + len(_json(tail))
        if size <= limit:
            record_clipped("items", len(items) - count)
            return _json({"items": _page(value.page, count, render, label)})
    raise KnowledgeReadError(KnowledgeReadFailure.ITEM_TOO_LARGE)


def render_item(
    value: KnowledgeItemDto, project_id: str, limit: int, references: ChatReferences
) -> str:
    relations = len(value.relations.items) if value.relations else 0
    evidence = len(value.evidence.items) if value.evidence else 0
    version = value.approval_version
    while True:
        body = {
            "item": _render_unit(value.item, project_id, version, references),
            "relations": _optional_page(
                value.relations,
                relations,
                lambda x: _render_relation(x.relation, project_id, version, references, x.current),
                lambda x: references.relations.label_of(x.relation.id),
            ),
            "evidence": _optional_page(
                value.evidence,
                evidence,
                lambda x: _evidence(x, references),
                lambda x: references.evidence.label_of(x.id),
            ),
        }
        text = _json(body)
        if len(text) <= limit:
            record_clipped("relations", _dropped(value.relations, relations))
            record_clipped("evidence", _dropped(value.evidence, evidence))
            return text
        # 조회한 양쪽에 적어도 한 항목을 남겨, 빈 페이지로 제자리 재요청하지 않습니다.
        if relations <= 1 and evidence <= 1:
            raise KnowledgeReadError(KnowledgeReadFailure.ITEM_TOO_LARGE)
        relation_size = len(_json(body["relations"])) if relations > 1 else -1
        evidence_size = len(_json(body["evidence"])) if evidence > 1 else -1
        if relation_size >= evidence_size:
            relations -= 1
        else:
            evidence -= 1


def render_summary(
    value: KnowledgeSummaryDto, project_id: str, limit: int, references: ChatReferences
) -> str:
    """개념 요약입니다. 출처의 승인 항목도 번호를 받아 상세·탐색 도구로 이어집니다.

    요약이 만들어진 승인 버전으로 번호를 매깁니다 — 출처의 revision 이 그 버전의 것이라
    현재 버전으로 읽으면 다른 revision 을 가리킬 수 있습니다. stale 이면 모델이 이력으로 씁니다.
    """
    result = value.result
    body = {
        "status": value.status,
        "stale": value.stale,
        "description_revision": value.description_revision,
        "approval_version": value.approval_version,
        "generation": None
        if value.generation is None
        else {
            "description_revision": value.generation.description_revision,
            "approval_version": value.generation.approval_version,
            "error": value.generation.error,
            "unavailable_reason": value.generation.unavailable_reason,
        },
        "result": None
        if result is None
        else {
            "description_revision": result.description_revision,
            "approval_version": result.approval_version,
            "criteria": result.criteria,
            "statements": [
                {
                    "section": statement.section,
                    "title": statement.title,
                    "explanation": statement.explanation,
                    "sources": [
                        _source(source, project_id, result.approval_version, references)
                        for source in statement.sources
                    ],
                }
                for statement in result.statements
            ],
        },
    }
    text = _json(body)
    if len(text) > limit:
        raise KnowledgeReadError(KnowledgeReadFailure.SUMMARY_TOO_LARGE)
    return text


def _source(
    source: DescriptionSourceDto | ApprovedSourceDto,
    project_id: str,
    approval_version: int,
    references: ChatReferences,
) -> dict[str, object]:
    if isinstance(source, DescriptionSourceDto):
        return {"type": "DESCRIPTION", "revision": source.revision}
    return {
        "type": "APPROVED",
        "item": _label(source.item, project_id, approval_version, references),
        "evidence": [references.evidence.label_of(each) for each in source.evidence],
    }


def _render_unit(
    item: ApprovedItemDto, project_id: str, approval_version: int, references: ChatReferences
) -> dict[str, object]:
    """승인 항목 하나입니다. 목록·상세·탐색이 같은 모양을 씁니다."""
    return {
        "number": _label(item.reference, project_id, approval_version, references),
        "kind": item.kind,
        "content": item.content,
        "current": item.current,
        "task_status": item.task_status,
        "assignee": render_project_assignee(item.assignee),
        "due": render_due(item.due),
        "evidence": [references.evidence.label_of(each) for each in item.evidence],
    }


def _render_relation(
    relation: ApprovedRelationDto,
    project_id: str,
    approval_version: int,
    references: ChatReferences,
    current: bool = True,
) -> dict[str, object]:
    """관계 하나입니다. 양 끝점은 항목 번호라 모델이 그대로 상세·탐색에 넘길 수 있습니다.

    회의에서 확정된 관계는 이유가 없고 근거가 비어 있어 그 칸을 싣지 않습니다.
    """
    rendered: dict[str, object] = {
        "number": references.relations.label_of(relation.id),
        "source": _label(relation.source, project_id, approval_version, references),
        "target": _label(relation.target, project_id, approval_version, references),
        "kind": relation.kind,
        "label": relation.label,
        "conditions": relation.conditions,
        "current": current,
    }
    if relation.reason is not None:
        rendered["reason"] = relation.reason
    if relation.evidence:
        rendered["evidence"] = [references.evidence.label_of(each) for each in relation.evidence]
    return rendered


def _evidence(value: ApprovedEvidenceDto, references: ChatReferences) -> dict[str, object]:
    return {
        "number": references.evidence.label_of(value.id),
        "note": references.notes.label_of(str(value.note_id)),
        "text": value.text,
    }


def _dropped(
    value: KnowledgeEntriesDto[ApprovedEvidenceDto]
    | KnowledgeEntriesDto[KnowledgeRelationDto]
    | None,
    kept: int,
) -> int:
    return 0 if value is None else len(value.items) - kept


def _label(
    reference: ApprovedReferenceDto,
    project_id: str,
    approval_version: int,
    references: ChatReferences,
) -> str:
    return references.items.label_of(KnowledgeHandle(project_id, approval_version, reference))


def _optional_page[T: (ApprovedItemDto, ApprovedEvidenceDto, KnowledgeRelationDto)](
    value: KnowledgeEntriesDto[T] | None,
    count: int,
    render: Callable[[T], dict[str, object]],
    label: Callable[[T], str],
) -> dict[str, object] | None:
    return None if value is None else _page(value, count, render, label)


def _page[T: (ApprovedItemDto, ApprovedEvidenceDto, KnowledgeRelationDto)](
    value: KnowledgeEntriesDto[T],
    count: int,
    render: Callable[[T], dict[str, object]],
    label: Callable[[T], str],
) -> dict[str, object]:
    """이어 읽을 자리는 실제로 보여준 마지막 것의 번호입니다. 안 보인 것은 번호가 없습니다."""
    selected = value.items[:count]
    shortened = count < len(value.items)
    has_more = shortened or value.more
    return {
        "items": [render(item) for item in selected],
        "has_more": has_more,
        "next_after": label(selected[-1]) if has_more and selected else None,
    }


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
