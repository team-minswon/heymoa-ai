"""채팅 대역이 서버 조회를 케이스대로 답하고, 모르는 조회를 조용히 넘기지 않는지입니다."""

from typing import Any

import httpx
import pytest

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase, build_case
from benchmarks.chat.runtime.doubles import (
    FakeSearch,
    ServedRequest,
    UnexpectedRequestError,
    context_transport,
    provider_transport,
)
from heymoa.domain.value_objects.search import NoteScope

_KNOWLEDGE = "/internal/v1/projects/0PR0JECT00001/knowledge"


def _case(**raw: Any) -> ChatCase:
    return build_case({"name": "c", "why": "w", "profile": "workspace", "turns": []} | raw)


def _send_get(case: ChatCase, path: str, params: Any = None) -> httpx.Response:
    return _record_get(case, [], path, params)


def _record_get(
    case: ChatCase, requests: list[ServedRequest], path: str, params: Any = None
) -> httpx.Response:
    transport = context_transport(case, requests, line_interval_ms=30000)
    with httpx.Client(transport=transport, base_url="http://server") as client:
        return client.get(path, params=params)


def test_대역이_받은_요청을_받은_순서대로_기록한다() -> None:
    requests: list[ServedRequest] = []
    case = _case()

    _record_get(case, requests, f"{_KNOWLEDGE}/items")
    _record_get(case, requests, "/internal/v1/workspaces/0WS/notes")

    assert [each.path for each in requests] == [
        f"{_KNOWLEDGE}/items",
        "/internal/v1/workspaces/0WS/notes",
    ]


def test_승인_지식_요청은_프로젝트와_조회_조건을_기록한다() -> None:
    requests: list[ServedRequest] = []

    _record_get(_case(), requests, f"{_KNOWLEDGE}/relations", {"itemId": ["A", "B"], "hops": 1})

    assert (requests[0].project_id, requests[0].query) == (
        "0PR0JECT00001",
        {"itemId": ["A", "B"], "hops": ["1"]},
    )


def test_실패_응답은_상태와_실패_코드를_기록한다() -> None:
    requests: list[ServedRequest] = []
    stub = {"path": "items", "query": {}, "status": 409, "errorCode": "PROJECT_KNOWLEDGE_CONFLICT"}

    _record_get(_case(knowledge=[stub]), requests, f"{_KNOWLEDGE}/items")

    assert (requests[0].status, requests[0].error_code) == (409, "PROJECT_KNOWLEDGE_CONFLICT")


def test_성공_응답은_봉투의_데이터를_기록한다() -> None:
    requests: list[ServedRequest] = []
    data = {"approvalVersion": 3, "items": []}

    _record_get(
        _case(knowledge=[{"path": "items", "query": {}, "data": data}]),
        requests,
        f"{_KNOWLEDGE}/items",
    )

    assert requests[0].data == data


def test_모르는_요청도_답하지_않은_채로_기록한다() -> None:
    requests: list[ServedRequest] = []

    with pytest.raises(UnexpectedRequestError):
        _record_get(_case(), requests, "/internal/v1/unknown")

    assert requests[0].status is None


def test_provider_대역은_쓰기_요청도_막지_않고_받은_그대로_기록한다() -> None:
    requests: list[ServedRequest] = []
    stub = {"match": ["POST", "/issues"], "status": 201, "json": {"number": 1}}
    transport = provider_transport(_case(external=[stub]), requests)

    with httpx.Client(transport=transport) as client:
        response = client.post("https://api.github.com/repos/o/r/issues", json={"title": "t"})

    assert (response.status_code, [(r.method, r.content) for r in requests]) == (
        201,
        [("POST", '{"title":"t"}')],
    )


def _relations(item_id: str) -> dict[str, Any]:
    return {"path": "relations", "query": {"itemId": [item_id]}, "data": {"from": item_id}}


def test_케이스에_없는_승인_지식은_서버처럼_찾지_못함으로_답한다() -> None:
    response = _send_get(_case(), f"{_KNOWLEDGE}/items")

    assert (response.status_code, response.json()["error"]["code"]) == (404, "NOT_FOUND")


def test_케이스에_적은_승인_지식은_그대로_돌려준다() -> None:
    data = {"approvalVersion": 3, "items": []}
    case = _case(knowledge=[{"path": "items", "query": {}, "data": data}])

    response = _send_get(case, f"{_KNOWLEDGE}/items")

    assert response.json()["data"] == data


def test_같은_경로도_조회_조건이_맞는_응답을_고른다() -> None:
    case = _case(knowledge=[_relations("0ITEM0000000A"), _relations("0ITEM0000000B")])

    response = _send_get(case, f"{_KNOWLEDGE}/relations", {"itemId": "0ITEM0000000B", "hops": 1})

    assert response.json()["data"] == {"from": "0ITEM0000000B"}


def test_조회_조건이_다르면_찾지_못함으로_답한다() -> None:
    case = _case(knowledge=[_relations("0ITEM0000000A")])

    response = _send_get(case, f"{_KNOWLEDGE}/relations", {"itemId": "0ITEM0000000C"})

    assert response.status_code == 404


def test_케이스가_적은_실패_응답은_서버_실패_봉투로_돌려준다() -> None:
    stub = {"path": "items", "query": {}, "status": 409, "errorCode": "PROJECT_KNOWLEDGE_CONFLICT"}

    response = _send_get(_case(knowledge=[stub]), f"{_KNOWLEDGE}/items")

    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "PROJECT_KNOWLEDGE_CONFLICT",
    )


def test_프로젝트를_적은_응답은_그_프로젝트_조회에만_답한다() -> None:
    stub = {"path": "items", "query": {}, "projectId": "0PR0JECT00002", "data": {"only": "B"}}

    response = _send_get(_case(knowledge=[stub]), f"{_KNOWLEDGE}/items")

    assert response.status_code == 404


def test_같은_조회를_다시_하면_차례에_맞는_응답을_준다() -> None:
    conflict = {
        "path": "items",
        "query": {},
        "attempt": 1,
        "status": 409,
        "errorCode": "PROJECT_KNOWLEDGE_CONFLICT",
    }
    retried = {"path": "items", "query": {}, "attempt": 2, "data": {"approvalVersion": 8}}
    case = _case(knowledge=[conflict, retried])

    with httpx.Client(
        transport=context_transport(case, [], line_interval_ms=30000), base_url="http://server"
    ) as client:
        statuses = [client.get(f"{_KNOWLEDGE}/items").status_code for _ in range(2)]

    assert statuses == [409, 200]


def test_차례를_적은_응답이_앞에_적은_일반_응답보다_먼저_답한다() -> None:
    generic = {"path": "items", "query": {}, "data": {"approvalVersion": 7}}
    retried = {"path": "items", "query": {}, "attempt": 2, "data": {"approvalVersion": 8}}
    case = _case(knowledge=[generic, retried])

    with httpx.Client(
        transport=context_transport(case, [], line_interval_ms=30000), base_url="http://server"
    ) as client:
        versions = [
            client.get(f"{_KNOWLEDGE}/items").json()["data"]["approvalVersion"] for _ in range(2)
        ]

    assert versions == [7, 8]


def test_조회_조건을_더_적은_응답이_앞에_적은_일반_응답보다_먼저_답한다() -> None:
    generic = {"path": "items", "query": {}, "data": {"page": "first"}}
    next_page = {
        "path": "items",
        "query": {"afterItemId": "0ITEM0000030"},
        "data": {"page": "next"},
    }
    case = _case(knowledge=[generic, next_page])

    response = _send_get(case, f"{_KNOWLEDGE}/items", {"afterItemId": "0ITEM0000030"})

    assert response.json()["data"] == {"page": "next"}


def test_노트_컨텍스트는_받은_간격으로_전사_시각을_매긴다() -> None:
    case = _case(note_bodies={"0NOTE0000001": {"transcript": ["첫 줄", "둘째 줄"]}})
    transport = context_transport(case, [], line_interval_ms=1000)

    with httpx.Client(transport=transport, base_url="http://server") as client:
        body = client.get("/internal/v1/notes/0NOTE0000001/context").json()

    assert [line["startMs"] for line in body["data"]["transcript"]] == [0, 1000]


async def test_검색_대역은_받은_길이보다_짧은_검색어로는_답하지_않는다() -> None:
    hits = [{"noteId": "0NOTE0000001", "text": "배포 일정", "startMs": 0}]
    search = FakeSearch(hits, min_term_chars=3)

    found = await search.find_similar(NoteScope("0WS", ("0NOTE0000001",)), "배포", 5)

    assert found == []


def test_모르는_서버_경로는_실패로_드러낸다() -> None:
    with pytest.raises(UnexpectedRequestError):
        _send_get(_case(), "/internal/v1/unknown")


def test_회의록을_붙인_케이스는_그_회의록이_워크스페이스_목록에_선다() -> None:
    case = _case(profile="note", note={"title": "주간 회의"})

    notes = _send_get(case, "/internal/v1/workspaces/0WS/notes").json()["data"]["notes"]

    assert [note["noteId"] for note in notes] == [EVAL_NOTE_ID]


def test_이미_목록에_있는_회의록은_두_번_세우지_않는다() -> None:
    listed = [{"noteId": EVAL_NOTE_ID, "title": "주간 회의"}]
    case = _case(profile="note", note={"title": "주간 회의"}, workspace_notes=listed)

    notes = _send_get(case, "/internal/v1/workspaces/0WS/notes").json()["data"]["notes"]

    assert len(notes) == 1


_NOTE = "0NOTE0000001"
_CHANGES = [
    {"cursor": "1", "operation": "CREATE", "revisions": [{"revision": 1}]},
    {"cursor": "2", "operation": "AMEND", "revisions": [{"revision": 2}]},
]


def test_명제_피드는_케이스에_적은_변경을_돌려준다() -> None:
    case = _case(proposal_changes={_NOTE: _CHANGES})

    body = _send_get(case, f"/internal/v1/notes/{_NOTE}/proposal-changes").json()

    assert [each["cursor"] for each in body["data"]["changes"]] == ["1", "2"]


def test_명제_피드는_커서_뒤를_limit_만큼_준다() -> None:
    case = _case(proposal_changes={_NOTE: _CHANGES})

    body = _send_get(
        case, f"/internal/v1/notes/{_NOTE}/proposal-changes", {"since": "1", "limit": 1}
    ).json()

    assert [each["cursor"] for each in body["data"]["changes"]] == ["2"]


def test_명제를_안_적은_회의는_빈_피드다() -> None:
    """실시간 lane 이 안 돈 회의와 같습니다."""
    body = _send_get(_case(), f"/internal/v1/notes/{_NOTE}/proposal-changes").json()

    assert body["data"]["changes"] == []


def test_전사_구간은_노트_전사를_좌표로_자른다() -> None:
    case = _case(note_bodies={_NOTE: {"transcript": ["하나", "둘", "셋", "넷"]}})

    body = _send_get(
        case, f"/internal/v1/notes/{_NOTE}/transcript", {"after": 1, "limit": 2}
    ).json()

    assert [(each["sequence"], each["text"]) for each in body["data"]["segments"]] == [
        (2, "둘"),
        (3, "셋"),
    ]


def test_전사_구간의_시각은_노트_컨텍스트와_같다() -> None:
    case = _case(note_bodies={_NOTE: {"transcript": ["하나", "둘"]}})

    body = _send_get(case, f"/internal/v1/notes/{_NOTE}/transcript", {"after": 1}).json()

    assert body["data"]["segments"][0]["startedAtMs"] == 30000
