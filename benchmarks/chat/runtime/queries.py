"""APP-1160 의 조회 경로(`/internal/v2/…/query/*`)를 케이스가 적은 원천으로 답하는 대역입니다.

응답 모양은 docs 계약(`openapi3-server.yml` 의 `Agent*Response`)을 따릅니다. 원천은 케이스가 이미 적은
것뿐입니다 — 승인 지식은 v1 조회 녹음(`knowledge`), 명제는 변경 피드(`proposal_changes`), 전사는 회의록 본문입니다.
케이스에 원천이 없는 안건·프로젝트 회의 목록·회의 사이 연결은 v1 대역처럼 빈 결과입니다.
"""

import re
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from benchmarks.chat.cases import ChatCase, KnowledgeStub

__all__ = ["QUERY_ROUTES", "query_response"]

QUERY_ROUTES = (
    "/internal/v2/projects/{projectId}/query/knowledge",
    "/internal/v2/projects/{projectId}/query/knowledge/{itemId}",
    "/internal/v2/projects/{projectId}/query/knowledge-relations",
    "/internal/v2/projects/{projectId}/query/meetings",
    "/internal/v2/projects/{projectId}/query/meetings/{sourceNoteId}/links",
    "/internal/v2/notes/{noteId}/query/agendas",
    "/internal/v2/notes/{noteId}/query/agendas/{agendaId}",
    "/internal/v2/notes/{noteId}/query/proposals",
    "/internal/v2/notes/{noteId}/query/proposals/{proposalId}",
    "/internal/v2/notes/{noteId}/query/proposal-relations",
    "/internal/v2/notes/{noteId}/query/transcript",
)
"""대역이 답하는 조회 경로(계약의 꼴)입니다. 계약과 대역 둘 다와 맞는지 시험이 봅니다."""

_PAGE_LIMIT = 50
"""요청이 `limit` 을 안 주었을 때의 쪽 크기입니다. 케이스의 원천은 이보다 작아 한 쪽에 다 듭니다."""

_FINALIZED_AT = "2026-08-01T00:00:00Z"
_NO_SPEAKER = {"participantId": None, "name": None, "label": None, "guestId": None, "userId": None}
_ITEM_KEYS = ("reference", "current", "due", "kind", "assignee", "taskStatus", "content")
_PROPOSAL_KEYS = ("proposalId", "revision", "kind", "status", "closeReason", "content")

Params = httpx.QueryParams
Attempts = Callable[[str, str, Params], int]


def query_response(
    case: ChatCase, path: str, params: Params, attempt: Attempts, line_interval_ms: int
) -> httpx.Response | None:
    """조회 경로면 응답을, 아니면 `None` 을 돌려줍니다. `attempt` 는 같은 조회가 몇 번째인지 셉니다."""
    if found := re.fullmatch(r"/internal/v2/projects/([^/]+)/query/(.+)", path):
        project, rest = found.groups()
        return _project_query(case, project, rest, params, attempt)
    if found := re.fullmatch(r"/internal/v2/notes/([^/]+)/query/(.+)", path):
        note, rest = found.groups()
        return _note_query(case, note, rest, params, line_interval_ms)
    return None


def _project_query(
    case: ChatCase, project: str, rest: str, params: Params, attempt: Attempts
) -> httpx.Response | None:
    if rest == "meetings":
        return _ok({"meetings": [], "hasMore": False, "nextNoteId": None, "nextStartedAt": None})
    if found := re.fullmatch(r"meetings/([^/]+)/links", rest):
        return _ok(_empty_links(found.group(1)))
    route = {"knowledge": "items", "knowledge-relations": "relations"}.get(rest, "items/")
    if route == "items/" and not rest.startswith("knowledge/"):
        return None
    failed = _injected_failure(case, project, route, params, attempt(project, rest, params))
    if failed is not None:
        return failed
    graph = _Graph(case, project)
    if not graph.known:
        return _missing("케이스에 승인 지식이 없습니다")
    if rest == "knowledge":
        return _ok(graph.page(params))
    if rest == "knowledge-relations":
        return _ok(graph.traverse(params))
    detail = graph.detail(rest.removeprefix("knowledge/"), params)
    return _ok(detail) if detail is not None else _missing("승인 항목이 없습니다")


def _note_query(
    case: ChatCase, note: str, rest: str, params: Params, line_interval_ms: int
) -> httpx.Response | None:
    if rest == "agendas":
        return _ok({"agendas": [], "hasMore": False, "nextAgendaId": None})
    if rest.startswith("agendas/"):
        return _missing("안건이 없습니다")
    revisions = _revisions(case, note)
    if rest == "proposals":
        return _ok(_proposal_page(revisions, params))
    if rest.startswith("proposals/"):
        source = _proposal_source(case, note, revisions, rest.removeprefix("proposals/"), params)
        return _ok(source) if source is not None else _missing("명제가 없습니다")
    if rest == "proposal-relations":
        return _ok(_proposal_graph(revisions, params))
    if rest == "transcript":
        return _transcript_page(case, note, params, line_interval_ms)
    return None


class _Graph:
    """한 프로젝트의 녹음된 승인 항목과 관계입니다. v1 목록·관계·상세 녹음을 합칩니다."""

    def __init__(self, case: ChatCase, project: str) -> None:
        recorded: list[dict[str, Any]] = [
            stub.data
            for stub in case.knowledge
            if stub.status == 200 and stub.data and stub.project_id in (None, project)
        ]
        self.version = next(
            (data["approvalVersion"] for data in recorded if "approvalVersion" in data), 0
        )
        self.items: dict[str, dict[str, Any]] = {}
        self.relations: dict[str, dict[str, Any]] = {}
        for data in recorded:
            for item in [*data.get("items", []), *([data["item"]] if "item" in data else [])]:
                if isinstance(item, dict) and "reference" in item:
                    self.items.setdefault(item["reference"]["itemId"], _item(item))
            listed = data.get("relations", [])
            for relation in listed.get("items", []) if isinstance(listed, dict) else listed:
                self.relations.setdefault(relation["id"], relation)
        self.known = bool(recorded)

    def page(self, params: Params) -> dict[str, Any]:
        current = params.get("currentOnly", "true") == "true"
        kind = params.get("kind")
        rows = [
            each
            for each in self.items.values()
            if (not current or each["current"]) and kind in (None, each["kind"])
        ]
        shown, more = _after(
            rows, lambda row: row["reference"]["itemId"], params.get("afterItemId"), params
        )
        return {
            "approvalVersion": self.version,
            "items": shown,
            "hasMore": more,
            "nextItemId": shown[-1]["reference"]["itemId"] if more else None,
        }

    def detail(self, item_id: str, params: Params) -> dict[str, Any] | None:
        item = self.items.get(item_id)
        if item is None:
            return None
        touching = [
            _relation(each, 1)
            for each in self.relations.values()
            if item_id in (each["source"]["itemId"], each["target"]["itemId"])
        ]
        if params.get("relationLimit") == "0":
            touching = []
        return {
            "approvalVersion": self.version,
            "item": item,
            "relations": _whole(touching),
            "evidence": _whole([]),
            "origins": _whole([]),
        }

    def traverse(self, params: Params) -> dict[str, Any]:
        """시작 항목에서 요청한 방향으로 `hops` 단계까지 녹음된 관계를 따라갑니다."""
        frontier = set(_listed(params, "itemIds"))
        direction = params.get("direction", "BOTH")
        hops = int(params.get("hops", 1))
        kinds = set(_listed(params, "kinds"))
        current = params.get("currentOnly", "true") == "true"
        reached: dict[str, dict[str, Any]] = {}
        depth = 0
        seen = set(frontier)
        for hop in range(1, hops + 1):
            step = [
                each
                for each in self.relations.values()
                if each["id"] not in reached
                and (not kinds or each["kind"] in kinds)
                and (not current or each.get("current", True))
                and _faces(direction, each, frontier)
            ]
            if not step:
                break
            depth = hop
            for each in step:
                reached[each["id"]] = _relation(each, hop)
            frontier = {end for each in step for end in _ends(each)} - seen
            seen |= frontier
        relations = list(reached.values())
        limit = int(params.get("limit", _PAGE_LIMIT))
        touched = {end for each in relations for end in _ends(each)} | set(
            _listed(params, "itemIds")
        )
        matched = self._matched(touched - set(_listed(params, "itemIds")), params)
        stop = (
            "TARGET_FOUND"
            if matched and params.get("stopOnTarget", "true") == "true"
            else "EXHAUSTED"
        )
        return {
            "approvalVersion": self.version,
            "items": [self.items[each] for each in sorted(touched) if each in self.items],
            "relations": relations[:limit],
            "matchedItemIds": matched,
            "truncated": len(relations) > limit,
            "stopReason": "LIMIT" if len(relations) > limit else stop,
            "reachedDepth": depth,
            "relationQueries": max(depth, 1),
            "continuations": [],
        }

    def _matched(self, reached: set[str], params: Params) -> list[str]:
        """도달한 항목 중 목표 조건에 맞는 것입니다. 목표 조건이 없으면 빈 목록입니다."""
        wanted = set(_listed(params, "targetItemIds"))
        kind, status = params.get("targetKind"), params.get("targetStatus")
        if not (wanted or kind or status):
            return []
        return sorted(
            each
            for each in reached
            if each in self.items
            and (not wanted or each in wanted)
            and kind in (None, self.items[each]["kind"])
            and status in (None, self.items[each]["taskStatus"])
        )


def _injected_failure(
    case: ChatCase, project: str, route: str, params: Params, attempt: int
) -> httpx.Response | None:
    """케이스가 v1 조회에 심은 실패를 같은 차례의 v2 조회에도 줍니다. 실패를 재는 케이스가 경로 이전으로 사라지지 않게 합니다."""
    for stub in case.knowledge:
        if stub.status != 200 and _is_route(stub, route) and stub.project_id in (None, project):
            if stub.attempt in (None, attempt):
                error = {"code": stub.error_code, "message": "케이스가 적은 실패 응답입니다"}
                return httpx.Response(
                    stub.status, json={"success": False, "data": None, "error": error}
                )
    return None


def _is_route(stub: KnowledgeStub, route: str) -> bool:
    return stub.path == route or (route == "items/" and stub.path.startswith("items/"))


def _revisions(case: ChatCase, note: str) -> list[dict[str, Any]]:
    """명제 피드의 판 전부입니다. 같은 판이 여러 변경에 실리면 하나로 셉니다."""
    rows = {
        (row["proposalId"], row["revision"]): row
        for change in case.proposal_changes.get(note, [])
        for row in change.get("revisions", [])
    }
    return sorted(
        rows.values(), key=lambda row: (row["createdSequence"], row["proposalId"], row["revision"])
    )


def _latest(revisions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in revisions:
        if row["revision"] >= latest.get(row["proposalId"], row)["revision"]:
            latest[row["proposalId"]] = row
    return latest


def _proposal_page(revisions: list[dict[str, Any]], params: Params) -> dict[str, Any]:
    current = params.get("currentOnly", "true") == "true"
    rows = list(_latest(revisions).values()) if current else revisions
    kind, status = params.get("kind"), params.get("status")
    rows = [
        row
        for row in rows
        if kind in (None, row["kind"])
        and status in (None, row["status"])
        and not params.get("agendaId")
    ]
    after = params.get("afterProposalId")
    if after is not None:
        after = f"{after}:{params.get('afterRevision', '')}"
    shown, more = _after(rows, lambda row: f"{row['proposalId']}:{row['revision']}", after, params)
    return {
        "proposals": [_proposal(row) for row in shown],
        "hasMore": more,
        "nextProposalId": shown[-1]["proposalId"] if more else None,
        "nextRevision": shown[-1]["revision"] if more else None,
    }


def _proposal_source(
    case: ChatCase, note: str, revisions: list[dict[str, Any]], proposal_id: str, params: Params
) -> dict[str, Any] | None:
    asked = params.get("revision")
    rows = [row for row in revisions if row["proposalId"] == proposal_id]
    if asked is not None:
        rows = [row for row in rows if str(row["revision"]) == asked]
    if not rows:
        return None
    row = max(rows, key=lambda each: each["revision"])
    lines = _lines(case, note)
    citations = [
        {
            "citationId": f"{proposal_id[:9]}{index:04d}",
            "sequence": cited["sequence"],
            "role": cited["role"],
            "segmentId": cited["segmentId"],
            "text": lines[cited["sequence"] - 1] if 0 < cited["sequence"] <= len(lines) else "",
            "startedAtMs": 0,
            "endedAtMs": 0,
            "speaker": _NO_SPEAKER,
        }
        for index, cited in enumerate(row.get("citations", []), start=1)
    ]
    return {
        "proposal": _proposal(row),
        "citations": citations,
        "hasMoreEvidence": False,
        "nextCitationId": None,
        "agendas": [],
        "hasMoreAgendas": False,
        "nextAgendaId": None,
    }


def _proposal_graph(revisions: list[dict[str, Any]], params: Params) -> dict[str, Any]:
    """케이스에 명제 사이 관계 원천이 없어 시작 명제만 싣고 관계는 비웁니다."""
    latest = _latest(revisions)
    asked = _listed(params, "proposalIds")
    return {
        "proposals": [_proposal(latest[each]) for each in asked if each in latest],
        "relations": [],
        "matchedProposalIds": [],
        "truncated": False,
        "stopReason": "EXHAUSTED",
        "reachedDepth": 0,
        "relationQueries": 1,
        "continuations": [],
    }


def _transcript_page(
    case: ChatCase, note: str, params: Params, line_interval_ms: int
) -> httpx.Response:
    lines = _lines(case, note)
    through = int(params.get("throughSequence", len(lines)))
    after = int(params.get("afterSequence", 0))
    limit = int(params.get("limit", _PAGE_LIMIT))
    last = min(after + limit, through, len(lines))
    ids = _segment_ids(case, note)
    segments = [
        {
            "sequence": sequence,
            "segmentId": ids.get(sequence, f"{note[:7]}{sequence:06d}"),
            "text": lines[sequence - 1],
            "startedAtMs": (sequence - 1) * line_interval_ms,
            "endedAtMs": sequence * line_interval_ms,
            "finalizedAt": _FINALIZED_AT,
            "speaker": _NO_SPEAKER,
            "speakerLabel": None,
        }
        for sequence in range(after + 1, last + 1)
    ]
    more = last < through
    return _ok(
        {
            "segments": segments,
            "throughSequence": through,
            "hasMore": more,
            "nextAfterSequence": last if more else None,
            "meetingEnded": not case.is_meeting_in_progress(note),
        }
    )


def _lines(case: ChatCase, note: str) -> list[str]:
    body = case.note_bodies.get(note, case.note or {})
    return list(body.get("transcript", []))


def _segment_ids(case: ChatCase, note: str) -> dict[int, str]:
    """명제 인용이 적은 전사 줄 id 입니다. 같은 줄은 인용과 전사 조회에서 같은 id 여야 합니다."""
    return {
        cited["sequence"]: cited["segmentId"]
        for row in _revisions(case, note)
        for cited in row.get("citations", [])
    }


def _empty_links(note: str) -> dict[str, Any]:
    return {
        "sourceNoteId": note,
        "phase": "LINKS",
        "stopReason": "EXHAUSTED",
        "notes": [],
        "meetingLinks": [],
        "agendaLinks": [],
        "conflicts": [],
        "hasMore": False,
        "nextLinkIndex": None,
        "nextBeforeCreatedAt": None,
        "nextBeforeRequestId": None,
        "requestId": None,
        "summaryRequestId": None,
        "callbackQueries": 0,
        "inspectedLinks": 0,
    }


def _after[T](
    rows: list[T], key: Callable[[T], str], after: str | None, params: Params
) -> tuple[list[T], bool]:
    """`after` 다음부터 `limit` 만큼과 뒤에 더 있는지입니다. 모르는 `after` 면 처음부터입니다."""
    keys = [key(row) for row in rows]
    start = keys.index(after) + 1 if after in keys else 0
    limit = int(params.get("limit", _PAGE_LIMIT))
    return rows[start : start + limit], start + limit < len(rows)


def _listed(params: Params, name: str) -> list[str]:
    """반복 파라미터와 쉼표 목록을 모두 받습니다."""
    return [value for group in params.get_list(name) for value in group.split(",") if value]


def _ends(relation: dict[str, Any]) -> Iterable[str]:
    return relation["source"]["itemId"], relation["target"]["itemId"]


def _faces(direction: str, relation: dict[str, Any], frontier: set[str]) -> bool:
    outgoing = relation["source"]["itemId"] in frontier
    incoming = relation["target"]["itemId"] in frontier
    return {"OUTGOING": outgoing, "INCOMING": incoming}.get(direction, outgoing or incoming)


def _item(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item.get(key) for key in _ITEM_KEYS}


def _relation(relation: dict[str, Any], hop: int) -> dict[str, Any]:
    kept = {key: value for key, value in relation.items() if key != "evidence"}
    return kept | {"hop": hop}


def _proposal(row: dict[str, Any]) -> dict[str, Any]:
    return {key: row.get(key) for key in _PROPOSAL_KEYS} | {
        "createdSequence": row["createdSequence"]
    }


def _whole(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"items": rows, "hasMore": False, "nextAfterId": None}


def _ok(data: Any) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _missing(message: str) -> httpx.Response:
    error = {"code": "NOT_FOUND", "message": message}
    return httpx.Response(404, json={"success": False, "data": None, "error": error})
