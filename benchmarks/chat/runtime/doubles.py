"""채팅 턴을 DB도 heymoa-server도 없이 돌리기 위한 대역들입니다.

**port 가 아니라 transport 를 바꿉니다.** 서버 컨텍스트와 provider 호출은 제품의 http 어댑터가
그대로 부르고, 대역은 그 밑에서 케이스가 적은 응답만 줍니다. 검색만 port 대역입니다 — 실물
인덱스가 없고, 여기서 재는 것은 검색 정확도가 아니라 모델의 행동입니다.

**대역은 받은 요청을 모으기만 합니다.** 호출 순서·외부 쓰기·프로젝트 격리를 판정하는 것은
규칙 층(`benchmarks/chat/checks.py`)입니다.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase, KnowledgeStub
from heymoa.application.interfaces.transcript_search import (
    RetrievedHit,
    TranscriptIndex,
    TranscriptSearch,
)
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScope, SearchHit

__all__ = [
    "FakeSearch",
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

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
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


def _note_context_response(case: ChatCase, note_id: str, line_interval_ms: int) -> httpx.Response:
    """요청한 노트의 컨텍스트입니다. 케이스에 그 노트 본문이 없으면 케이스의 기본 노트를 줍니다."""
    note = case.note_bodies.get(note_id, case.note or {})
    transcript = [
        {"text": line, "startMs": at * line_interval_ms}
        for at, line in enumerate(note.get("transcript", []))
    ]
    return _success_response(
        {
            "noteId": note_id,
            "title": note.get("title", ""),
            "meetingStatus": note.get("meetingStatus", "ENDED"),
            "transcript": transcript,
            "analysis": note.get("analysis"),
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
    if not matched:
        return httpx.Response(404, json=_KNOWLEDGE_MISSING)
    stub = max(matched, key=lambda each: each.specificity)
    if stub.status == 200:
        return _success_response(stub.data)
    error = {"code": stub.error_code, "message": "케이스가 적은 실패 응답입니다"}
    return httpx.Response(stub.status, json={"success": False, "data": None, "error": error})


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
    return listed


class FakeSearch(TranscriptIndex, TranscriptSearch):
    """검색 결과를 케이스가 준 대로 돌려줍니다.

    **실제 pgvector가 아닙니다.** 평가가 보는 건 임베딩 검색의 정확도가 아니라 모델의 행동입니다 —
    본문 질문에 `transcripts.search`를 고르는가, 결과에 근거해 답하는가.

    **검색어가 hit 본문과 단어를 공유할 때만 답합니다.** 항상 주면 모델이 `query="회의"`처럼
    핵심어 없는 값으로 불러도 hit가 나와서, 무엇을 검색했는지가 검증되지 않습니다.
    """

    def __init__(self, hits: list[dict[str, Any]], *, min_term_chars: int) -> None:
        """
        Args:
            min_term_chars: 본문과 대조할 검색어 한 단어의 최소 길이입니다. 이보다 짧은 단어는
                조사처럼 아무 본문에나 우연히 들어 있어 대조에서 뺍니다.
        """
        # **`RetrievedHit` 으로 감쌉니다.** 실물 lane 이 그것을 내고 RRF 가 `channels` 를
        # 읽습니다 — 맨 `SearchHit` 을 주면 도구가 AttributeError 로 터집니다.
        self._hits = [
            RetrievedHit(
                SearchHit(
                    note_id=str(h["noteId"]), text=str(h["text"]), start_ms=int(h["startMs"])
                ),
                frozenset({RetrievalChannel.VECTOR}),
            )
            for h in hits
        ]
        self._joined = " ".join(str(h["text"]) for h in hits)
        self._min_term_chars = min_term_chars

    async def covered_by_live(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        return False

    async def reindex(self, note_id: str, chunks: Sequence[Any]) -> None:
        """평가는 색인을 안 합니다. hit를 미리 들고 시작합니다."""

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        # **부분 문자열로 봅니다.** 정확 토큰 비교는 조사에서 깨집니다 — 검색어 "리팩터링"이
        # 본문 "리팩터링은"과 안 맞아 올바른 검색을 틀렸다고 봅니다.
        terms = (w for w in query.split() if len(w) >= self._min_term_chars)
        if not any(w in self._joined for w in terms):
            return []
        ids = set(scope.note_ids)
        # 실제 구현처럼 limit을 지킵니다 — 안 지키면 모델이 limit=0으로 잘못 불러도
        # 평가만 hit를 줘서 실제 경로와 갈라집니다.
        return [found for found in self._hits if found.hit.note_id in ids][:limit]
