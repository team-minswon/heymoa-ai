"""채팅 턴을 DB도 heymoa-server도 없이 돌리기 위한 대역들입니다.

**port 가 아니라 transport 를 바꿉니다.** 서버 컨텍스트와 provider 호출은 제품의 http 어댑터가
그대로 부르고, 대역은 그 밑에서 케이스가 적은 응답만 줍니다. 검색만 port 대역이고
`benchmarks/chat/runtime/search.py` 에 있습니다.

**대역은 받은 요청을 모으기만 합니다.** 호출 순서·외부 쓰기·프로젝트 격리를 판정하는 것은
규칙 층(`benchmarks/chat/checks.py`)입니다.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase, KnowledgeStub
from benchmarks.chat.runtime.proposal_candidates import proposal_candidates
from benchmarks.chat.runtime.queries import query_response

__all__ = [
    "ServedRequest",
    "UnexpectedRequestError",
    "context_transport",
    "provider_transport",
]

_KNOWLEDGE_MISSING = {
    "success": False,
    "data": None,
    "error": {"code": "NOT_FOUND", "message": "케이스에 승인 지식이 없습니다"},
}
"""승인 지식이 없는 프로젝트에 서버가 내는 응답 모양입니다. 도구는 이것을 조회 실패로 모델에게 알립니다."""

Handler = Callable[[httpx.Request], httpx.Response]

_DEFAULT_LIMIT = 100
"""명제 피드와 전사 조회의 계약 기본 건수입니다."""


class UnexpectedRequestError(AssertionError):
    """대역이 모르는 요청입니다.

    조용한 기본 응답을 주면 "빈 결과 성공"과 진짜 실패가 안 갈립니다.
    """


@dataclass(frozen=True, slots=True)
class ServedRequest:
    """대역이 받은 요청 하나와 그 응답입니다. 판정하지 않고 받은 그대로 적습니다."""

    method: str
    path: str
    query: dict[str, list[str]]
    """조회 파라미터입니다. 같은 이름이 여럿일 수 있어(`itemId`) 늘 목록입니다."""

    status: int | None
    """응답 상태입니다. 대역이 모르는 요청이라 답하지 않았으면 해당 없음입니다."""

    error_code: str | None = None
    """실패 응답 봉투의 `error.code` 입니다."""

    data: Any = None
    """응답 본문의 `data` 입니다. 승인 버전·항목·관계를 규칙 층이 여기서 읽습니다."""

    content: str = ""
    """요청 본문입니다. GraphQL 은 조회도 POST 라 쓰기인지 본문으로 가립니다."""

    project_id: str | None = None
    """경로에 프로젝트가 있는 요청의 프로젝트입니다."""


def context_transport(
    case: ChatCase, requests: list[ServedRequest], *, line_interval_ms: int
) -> httpx.MockTransport:
    """heymoa-server 대역. 노트 컨텍스트·워크스페이스 목록·승인 지식·명제 피드·전사 구간 조회를 케이스대로 돌려줍니다.

    **여기서 근거를 기록하지 않습니다.** 모델이 실제로 받은 것은 `EvidenceCallback`이 잡습니다 —
    이 자리에서 잡으려면 도구·컨텍스트 조립이 하는 변환(목록 포맷·전사 자르기)을 손으로
    재현해야 하고, 변환이 하나 늘 때마다 어긋납니다 (APP-179).

    Args:
        requests: 받은 요청을 받은 순서대로 더할 목록입니다.
        line_interval_ms: 합성 전사에는 시각이 없어, 노트 컨텍스트의 줄마다 이만큼씩 시각을 늘립니다.
    """

    # 같은 승인 지식 조회가 몇 번째인지 셉니다. 재조회마다 응답이 달라야 하는 케이스가 이 수로 고릅니다.
    requested: Counter[tuple[str, str, str]] = Counter()

    def attempt(project: str, route: str, params: httpx.QueryParams) -> int:
        key = (project, route, str(sorted(params.multi_items())))
        requested[key] += 1
        return requested[key]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
        if "approvalId" in request.url.params:
            return _write_refused()
        agent = _agent_read(case, path)
        if agent is not None:
            return _success_response(agent)
        if found := re.fullmatch(r"/internal/v2/notes/([^/]+)/query/proposal-candidates", path):
            note_id = found.group(1)
            if note_id not in case.proposal_changes:
                raise UnexpectedRequestError(f"명제 원천이 없는 후보 요청입니다: {path}")
            try:
                data = proposal_candidates(case.proposal_changes[note_id], request.url.params)
            except (KeyError, ValueError) as error:
                raise UnexpectedRequestError(
                    f"후보 wire의 명시 원천이 부족합니다: {path}"
                ) from error
            return _success_response(data)
        queried = query_response(case, path, request.url.params, attempt, line_interval_ms)
        if queried is not None:
            return queried
        if "/workspaces/" in path:
            return _success_response({"notes": _workspace_notes(case)})
        if "/knowledge/" in path:
            project, suffix = path.split("/projects/", 1)[1].split("/knowledge/", 1)
            key = (project, suffix, str(sorted(request.url.params.multi_items())))
            requested[key] += 1
            knowledge = _KnowledgeRequest(project, suffix, request.url.params)
            return _knowledge_response(case, knowledge, requested[key])
        if not path.startswith("/internal/v1/notes/"):
            raise UnexpectedRequestError(f"대역이 모르는 서버 요청입니다: {request.url.path}")
        note_id, suffix = path.split("/")[-2:]
        if suffix == "proposal-changes":
            return _proposal_changes_response(case, note_id, request.url.params)
        if suffix == "transcript":
            return _transcript_response(case, note_id, request.url.params, line_interval_ms)
        if suffix != "context":
            raise UnexpectedRequestError(f"대역이 모르는 서버 요청입니다: {request.url.path}")
        # `/notes/{id}/context` — path의 note_id를 봅니다. workspace에서 모델이 검색 결과의
        # 노트를 `notes.read`로 확인할 때, 요청한 노트를 돌려줘야 실제 서비스와 같습니다.
        return _note_context_response(case, note_id, line_interval_ms)

    return httpx.MockTransport(_record_requests(handler, requests))


def _write_refused() -> httpx.Response:
    """에이전트 쓰기(쿼리 `approvalId`)에 늘 주는 거절입니다. 벤치마크에는 승인 행이 없어 server 도 같은 코드로 거절합니다."""
    return httpx.Response(
        403,
        json={
            "success": False,
            "data": None,
            "error": {
                "code": "AGENT_APPROVAL_INVALID",
                "message": "벤치마크는 heymoa 쓰기를 실행하지 않습니다",
            },
        },
    )


AGENT_READ_ROUTES = (
    "/internal/v2/workspaces/{workspaceId}/query/tasks",
    "/internal/v1/workspaces/{workspaceId}/tasks/search",
    "/internal/v1/workspaces/{workspaceId}/members",
    "/internal/v1/workspaces/{workspaceId}/guests",
    "/internal/v1/workspaces/{workspaceId}/projects",
    "/internal/v1/workspaces/{workspaceId}/projects/{projectId}/tasks",
    "/internal/v1/notes/{noteId}",
    "/internal/v1/notes/{noteId}/agendas",
    "/internal/v1/notes/{noteId}/meeting-review",
    "/internal/v1/notes/{noteId}/meeting-review/summary",
    "/internal/v1/notes/{noteId}/tidy-status",
    "/internal/v1/projects/{projectId}/meeting-links",
)
"""대역이 답하는 에이전트 읽기 경로(계약의 꼴)입니다. 계약과 대역 둘 다와 맞는지 시험이 봅니다."""

_WORKSPACE_READ = re.compile(
    r"^/internal/v1/workspaces/[^/]+/(tasks/search|members|guests|projects(?:/([^/]+)/tasks)?)$"
)
_MEETING_LINKS_READ = re.compile(r"^/internal/v1/projects/[^/]+/meeting-links$")
_NOTE_READ = re.compile(
    r"^/internal/v1/notes/([^/]+)(?:/(agendas|meeting-review|meeting-review/summary|tidy-status))?$"
)


def _agent_read(case: ChatCase, path: str) -> Any:
    """에이전트 읽기 경로(APP-929)의 `data` 입니다. 케이스에 없는 것은 계약 모양의 빈 값입니다. 다른 경로면 `None`."""
    if re.fullmatch(r"/internal/v2/workspaces/[^/]+/query/tasks", path):
        return {
            "tasks": [],
            "totalCount": 0,
            "counts": {"open": 0, "completed": 0, "cancelled": 0},
            "hasMore": False,
            "nextDue": None,
            "nextTaskId": None,
        }
    if found := _WORKSPACE_READ.match(path):
        route, project = found.groups()
        if route == "tasks/search" or project is not None:
            return {"tasks": []}
        if route == "members":
            return {"members": []}
        if route == "guests":
            return {
                "guests": [],
                "hasMore": False,
                "totalCount": 0,
                "nextGuestId": None,
                "nextDisplayName": None,
            }
        return {"projects": [_project(each) for each in case.project_ids]}
    if _MEETING_LINKS_READ.match(path):
        return {"notes": [], "meetingLinks": [], "agendaLinks": []}
    found = _NOTE_READ.match(path)
    if found is None or found.group(1) == "transcript-cursors":
        return None
    note_id, route = found.groups()
    if route is None:
        return _agent_note(case, note_id)
    return {
        "agendas": {"agendas": []},
        "meeting-review": {"reviewId": "", "noteId": note_id, "reviewVersion": 0, "items": []},
        "meeting-review/summary": _review_summary(case, note_id),
        "tidy-status": {
            "noteId": note_id,
            "hasReview": False,
            "confirmed": False,
            "unnamedSpeakerCount": 0,
            "remainingItemCount": 0,
            "incompleteItems": [],
        },
    }[route]


_SUMMARY_VERSION = "0000000000001"


def _review_summary(case: ChatCase, note_id: str) -> dict[str, Any]:
    """케이스가 적은 회의 분석을 저장된 검토 요약으로 줍니다. 분석이 없거나 회의 중이면 `NOT_AVAILABLE` 입니다.

    케이스의 분석은 옛 세 칸(개요·결정·할 일)이라, 개요를 한 줄 요약으로, 결정·할 일 줄을 리드 문장으로 옮깁니다.
    """
    analysis = case.note_bodies.get(note_id, case.note or {}).get("analysis")
    if not analysis or case.is_meeting_in_progress(note_id):
        return {
            "noteId": note_id,
            "status": "NOT_AVAILABLE",
            "resultVersion": None,
            "headline": None,
            "lead": [],
            "agendas": [],
            "topics": [],
        }
    lead = [
        f"{label}: {line.removeprefix('- ').strip()}"
        for label, key in (("결정", "decisions"), ("할 일", "actionItems"))
        for line in str(analysis.get(key) or "").splitlines()
        if line.strip()
    ]
    overview = str(analysis.get("overview") or "").strip()
    return {
        "noteId": note_id,
        "status": "SUCCEEDED",
        "resultVersion": _SUMMARY_VERSION,
        "headline": {"text": overview, "topics": []} if overview else None,
        "lead": [{"text": text, "topics": []} for text in lead],
        "agendas": [],
        "topics": [],
    }


def _project(project_id: str) -> dict[str, Any]:
    return {"projectId": project_id, "name": project_id, "description": "", "workspaceId": ""}


def _agent_note(case: ChatCase, note_id: str) -> dict[str, Any]:
    """회의록 하나입니다. 제목·상태는 케이스 본문에서, 참석자는 케이스에 없어 비웁니다."""
    note = case.note_bodies.get(note_id, case.note or {})
    return {
        "noteId": note_id,
        "title": note.get("title", ""),
        "meetingStatus": "IN_PROGRESS"
        if case.is_meeting_in_progress(note_id)
        else note.get("meetingStatus", "ENDED"),
        "workspaceId": "",
        "projectId": "",
        "projectName": "",
        "participants": [],
        "createdAt": "2026-08-01T00:00:00Z",
        "updatedAt": "2026-08-01T00:00:00Z",
        "recordedDurationMs": 0,
    }


def _note_context_response(case: ChatCase, note_id: str, line_interval_ms: int) -> httpx.Response:
    """요청한 노트의 컨텍스트입니다. 케이스에 그 노트 본문이 없으면 케이스의 기본 노트를 줍니다."""
    note = case.note_bodies.get(note_id, case.note or {})
    lines = note.get("transcript", [])
    # 회의 중 조건입니다. 진행 중인 회의는 분석이 없습니다. 전사는 자르지 않습니다 — 전사 조회와
    # 검색 대역은 케이스 전사 전부를 보여 줘서, 여기만 자르면 도구마다 다른 전사를 보게 됩니다.
    live = case.is_meeting_in_progress(note_id)
    transcript = [{"text": line, "startMs": at * line_interval_ms} for at, line in enumerate(lines)]
    return _success_response(
        {
            "noteId": note_id,
            "title": note.get("title", ""),
            "meetingStatus": "IN_PROGRESS" if live else note.get("meetingStatus", "ENDED"),
            "transcript": transcript,
            "analysis": None if live else note.get("analysis"),
        }
    )


def _proposal_changes_response(
    case: ChatCase, note_id: str, params: httpx.QueryParams
) -> httpx.Response:
    """케이스가 적은 변경을 서버처럼 커서 뒤부터 `limit` 만큼 줍니다. 모르는 커서면 처음부터입니다."""
    changes = case.proposal_changes.get(note_id, [])
    cursors = [str(each.get("cursor")) for each in changes]
    since = params.get("since")
    start = cursors.index(since) + 1 if since in cursors else 0
    limit = int(params.get("limit", _DEFAULT_LIMIT))
    return _success_response({"changes": changes[start : start + limit]})


def _transcript_response(
    case: ChatCase, note_id: str, params: httpx.QueryParams, line_interval_ms: int
) -> httpx.Response:
    """노트 전사를 sequence(줄 번호, 1부터)로 잘라 줍니다. 시각은 노트 컨텍스트와 같은 간격입니다."""
    note = case.note_bodies.get(note_id, case.note or {})
    lines: list[str] = note.get("transcript", [])
    after = int(params.get("after", 0))
    limit = int(params.get("limit", _DEFAULT_LIMIT))
    segments = [
        {
            "sequence": at + 1,
            "text": lines[at],
            "startedAtMs": at * line_interval_ms,
            "speakerLabel": None,
        }
        for at in range(after, min(after + limit, len(lines)))
    ]
    return _success_response(
        {"segments": segments, "meetingEnded": True, "boundarySequence": len(lines)}
    )


def _success_response(data: Any) -> httpx.Response:
    """서버의 성공 응답 봉투입니다."""
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def provider_transport(case: ChatCase, requests: list[ServedRequest]) -> httpx.MockTransport:
    """Linear·GitHub 대역. 케이스가 적은 응답만 줍니다.

    Args:
        requests: 받은 요청을 받은 순서대로 더할 목록입니다. 서버 대역과 같은 목록을 넘기면 한 줄로 섞입니다.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        target = f"{request.method} {request.url} {request.content.decode('utf-8', 'replace')}"
        for stub in case.external:
            # 조각을 하나도 안 적은 stub은 아무것에도 안 맞습니다. 맞다고 보면 그것이
            # 모든 요청을 삼켜서, 모르는 요청을 거르는 장치가 케이스 하나로 꺼집니다.
            if stub.match and all(word in target for word in stub.match):
                return httpx.Response(stub.status, json=stub.body)
        raise UnexpectedRequestError(f"대역이 모르는 요청입니다: {target[:300]}")

    return httpx.MockTransport(_record_requests(handler, requests))


def _record_requests(handler: Handler, requests: list[ServedRequest]) -> Handler:
    """응답을 바꾸지 않고 요청과 응답을 기록합니다. 모르는 요청도 답하지 않은 채로 남깁니다."""

    def serve_and_record(request: httpx.Request) -> httpx.Response:
        try:
            response = handler(request)
        except UnexpectedRequestError:
            requests.append(_to_served_request(request, None))
            raise
        requests.append(_to_served_request(request, response))
        return response

    return serve_and_record


def _to_served_request(request: httpx.Request, response: httpx.Response | None) -> ServedRequest:
    body = response.json() if response is not None else None
    envelope: dict[str, Any] = body if isinstance(body, dict) else {}
    error = envelope.get("error")
    path = request.url.path
    params = request.url.params
    return ServedRequest(
        method=request.method,
        path=path,
        query={name: params.get_list(name) for name in params.keys()},
        status=response.status_code if response is not None else None,
        error_code=error.get("code") if isinstance(error, dict) else None,
        data=envelope.get("data"),
        content=request.content.decode("utf-8", "replace"),
        project_id=path.split("/projects/", 1)[1].split("/", 1)[0]
        if "/projects/" in path
        else None,
    )


@dataclass(frozen=True, slots=True)
class _KnowledgeRequest:
    """대역이 받은 승인 지식 조회 하나입니다."""

    project: str
    suffix: str
    """`/knowledge/` 뒤의 경로입니다."""

    params: httpx.QueryParams


def _knowledge_response(case: ChatCase, request: _KnowledgeRequest, attempt: int) -> httpx.Response:
    """승인 지식 조회를 케이스가 적은 응답으로 돌려줍니다. 맞는 것이 없으면 서버처럼 `NOT_FOUND` 입니다.

    여럿이 맞으면 조건을 더 적은 응답이 답하고, 같으면 먼저 적은 것입니다. 먼저 적은 것만 보면
    앞에 둔 일반 응답이 뒤의 `attempt=2` 응답을 가려 재조회 흐름을 잴 수 없습니다.
    """
    matched = [stub for stub in case.knowledge if _stub_matches(stub, request, attempt)]
    if not matched and request.suffix == "relations":
        composed = _relations_in_direction(case, request, attempt)
        if composed is not None:
            return _success_response(composed)
    if not matched and request.suffix.startswith("items/"):
        detail = _detail_from_recorded(case, request.suffix.removeprefix("items/"), request)
        if detail is not None:
            return _success_response(detail)
    if not matched:
        return httpx.Response(404, json=_KNOWLEDGE_MISSING)
    stub = max(matched, key=lambda each: each.specificity)
    if stub.status == 200:
        return _success_response(stub.data)
    error = {"code": stub.error_code, "message": "케이스가 적은 실패 응답입니다"}
    return httpx.Response(stub.status, json={"success": False, "data": None, "error": error})


def _relations_in_direction(
    case: ChatCase, request: _KnowledgeRequest, attempt: int
) -> dict[str, Any] | None:
    """요청한 시작 항목들을 덮는 녹음된 관계 조회를 요청한 방향에 맞게 거르고 합칩니다. 녹음이 없으면 `None` 입니다.

    모델이 녹음과 다른 방향(`BOTH` 등)으로 부르거나 녹음된 시작 항목에 다른 항목을 더해 부르면 서버는
    그 frontier 의 관계를 주는데, 대역이 `NOT_FOUND` 로 답하면 모델이 승인 지식이 없다고 답해 거짓
    부재가 됩니다. 녹음에 없는 방향·시작 항목의 관계는 없는 것으로 칩니다.
    """
    frontier = set(request.params.get_list("itemId"))
    answering = [
        stub
        for stub in case.knowledge
        if stub.status == 200
        and stub.data is not None
        and stub.path == "relations"
        and _stub_matches(
            replace(
                stub,
                query={k: v for k, v in stub.query.items() if k not in ("direction", "itemId")},
            ),
            request,
            attempt,
        )
    ]
    recorded = [stub.data for stub in answering if _covers(stub, frontier) and stub.data]
    if not recorded and frontier and frontier <= _known_items(case):
        # 녹음된 끝점을 frontier 로 다시 읽으면 서버는 그 항목에 닿는 관계를 줍니다(없으면 빈 목록).
        recorded = [stub.data for stub in answering if stub.data]
    if not recorded:
        return None
    direction = request.params.get("direction", "BOTH")
    relations = {
        relation["id"]: relation
        for data in recorded
        for relation in data["relations"]
        if _faces(direction, relation, frontier)
    }
    touched = {each[end]["itemId"] for each in relations.values() for end in ("source", "target")}
    items = {
        item["reference"]["itemId"]: item
        for data in recorded
        for item in data["items"]
        if item["reference"]["itemId"] in touched
    }
    truncated = any(data.get("truncated") for data in recorded)
    return recorded[0] | {
        "items": list(items.values()),
        "relations": list(relations.values()),
        "truncated": truncated,
    }


def _detail_from_recorded(
    case: ChatCase, item_id: str, request: _KnowledgeRequest
) -> dict[str, Any] | None:
    """녹음된 목록·관계 조회에서 항목 상세를 서버와 같은 모양으로 엮습니다. 그 항목이 녹음에 없으면 `None` 입니다.

    케이스가 관계 조회만 녹음했는데 모델이 항목 상세로 직접 관계를 읽으면, 서버는 같은 항목과
    관계를 주지만 대역은 `NOT_FOUND` 로 답해 거짓 부재가 됩니다. 녹음에 없는 근거 본문은 비웁니다.
    """
    recorded = [stub.data for stub in case.knowledge if stub.status == 200 and stub.data]
    items = [
        item
        for data in recorded
        for item in data.get("items", [])
        if item.get("reference", {}).get("itemId") == item_id
    ]
    if not items:
        return None
    relations = {
        relation["id"]: {key: value for key, value in relation.items() if key != "hop"}
        for data in recorded
        for relation in data.get("relations", [])
        if isinstance(relation, dict)
        and item_id in (relation["source"]["itemId"], relation["target"]["itemId"])
    }
    if request.params.get("relationLimit") == "0":
        relations = {}
    page = {"hasMore": False, "nextAfterId": None}
    return {
        "approvalVersion": next(
            (data["approvalVersion"] for data in recorded if "approvalVersion" in data), None
        ),
        "item": items[0],
        "relations": {"items": list(relations.values()), **page},
        "evidence": {"items": [], **page},
    }


def _known_items(case: ChatCase) -> set[str]:
    """녹음된 조회 어디엔가 항목으로 나온 id 입니다. 서버에 있는 항목이라 관계 조회가 404 가 아닙니다."""
    return {
        item["reference"]["itemId"]
        for stub in case.knowledge
        if stub.status == 200 and stub.data
        for item in stub.data.get("items", [])
        if isinstance(item, dict) and "reference" in item
    }


def _covers(stub: KnowledgeStub, frontier: set[str]) -> bool:
    """녹음의 시작 항목이 모두 요청 frontier 안에 있는가. 시작 항목을 안 적은 녹음은 무엇에나 맞습니다."""
    recorded = stub.query.get("itemId", [])
    return set([recorded] if isinstance(recorded, str) else recorded) <= frontier


def _faces(direction: str, relation: dict[str, Any], frontier: set[str]) -> bool:
    """frontier 에서 그 방향으로 볼 때 직접 관계인가입니다(`TraversalDirection.accepts_endpoints`)."""
    outgoing = relation["source"]["itemId"] in frontier
    incoming = relation["target"]["itemId"] in frontier
    return {"OUTGOING": outgoing, "INCOMING": incoming}.get(direction, outgoing or incoming)


def _stub_matches(stub: KnowledgeStub, request: _KnowledgeRequest, attempt: int) -> bool:
    """경로·프로젝트·차례·조회 조건이 모두 맞는가. 비워 둔 프로젝트·차례는 무엇에나 맞습니다."""
    return (
        stub.path == request.suffix
        and stub.project_id in (None, request.project)
        and stub.attempt in (None, attempt)
        and _query_matches(stub.query, request.params)
    )


def _query_matches(expected: dict[str, str | list[str]], params: httpx.QueryParams) -> bool:
    """적은 파라미터가 요청에 모두 같은 값으로 있는가. 여러 값은 순서 없이 집합으로 봅니다."""
    for name, value in expected.items():
        wanted = sorted(value) if isinstance(value, list) else [value]
        if sorted(params.get_list(name)) != wanted:
            return False
    return True


def _workspace_notes(case: ChatCase) -> list[dict[str, Any]]:
    """붙인 회의록은 워크스페이스 목록에도 있어야 합니다. 실제 서비스는 늘 그렇습니다.

    목록에 없으면 리트리버와 `notes.read` 가 경계 밖으로 보고 걸러서, 모델이 손에 있는
    전사를 두고 "회의록이 없다" 고 답합니다 — 모델이 아니라 대역의 결함이었습니다.
    """
    listed = list(case.workspace_notes)
    if (
        case.profile == "note"
        and case.note
        and not any(each.get("noteId") == EVAL_NOTE_ID for each in listed)
    ):
        listed.append(
            {
                "noteId": EVAL_NOTE_ID,
                "title": case.note.get("title", ""),
                "meetingStatus": case.note.get("meetingStatus", "ENDED"),
                "createdAt": "2026-08-01T00:00:00Z",
                "hasAnalysis": case.note.get("analysis") is not None,
            }
        )
    return [_listed_as_seen(case, each) for each in listed]


def _listed_as_seen(case: ChatCase, entry: dict[str, Any]) -> dict[str, Any]:
    """회의 중 조건이면 범위 회의를 목록에서도 진행 중·분석 없음으로 보입니다. 상세와 목록이 같아야 합니다."""
    if not case.is_meeting_in_progress(str(entry.get("noteId", ""))):
        return entry
    return entry | {"meetingStatus": "IN_PROGRESS", "hasAnalysis": False}
