"""채팅 대역이 서버 조회를 케이스대로 답하고, 모르는 조회를 조용히 넘기지 않는지입니다."""

import re
from dataclasses import replace
from typing import Any

import httpx
import pytest

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase, build_case
from benchmarks.chat.runtime.doubles import (
    AGENT_READ_ROUTES,
    ServedRequest,
    UnexpectedRequestError,
    context_transport,
    provider_transport,
)
from heymoa.infrastructure.tools.heymoa.reads import READS
from tests.contracts import read_contract
from tests.unit.infrastructure.server.test_server_contract import contract_path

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


def test_모르는_서버_경로는_실패로_드러낸다() -> None:
    with pytest.raises(UnexpectedRequestError):
        _send_get(_case(), "/internal/v1/unknown")


def test_명제_후보는_명시된_현재_판만_입력_순위로_돌려준다() -> None:
    ids = ["0000000000001", "0000000000002"]
    rows = [
        {
            "proposalId": identifier,
            "revision": revision,
            "kind": "DECISION",
            "status": "OPEN",
            "closeReason": None,
            "content": f"원문{identifier}-{revision}",
            "createdSequence": 42,
        }
        for identifier, revision in [(ids[0], 1), (ids[0], 2), (ids[1], 1)]
    ]
    case = _case(proposal_changes={EVAL_NOTE_ID: [{"cursor": "1", "revisions": rows}]})
    path = f"/internal/v2/notes/{EVAL_NOTE_ID}/query/proposal-candidates"
    params = {
        "candidateIds": f"{ids[0]},{ids[1]},{ids[0]}",
        "candidateRevisions": "1,1,2",
        "limit": 1,
    }
    first = _send_get(case, path, params).json()["data"]
    second = _send_get(
        case, path, params | {"afterCandidateIndex": first["nextCandidateIndex"]}
    ).json()["data"]
    assert first == {
        "proposals": [rows[2]],
        "nextCandidateIndex": 2,
        "examinedThroughCandidateIndex": 3,
        "batchExhausted": False,
    }
    assert second == {
        "proposals": [rows[1]],
        "nextCandidateIndex": None,
        "examinedThroughCandidateIndex": 3,
        "batchExhausted": True,
    }


@pytest.mark.parametrize(
    "changes",
    [None, [{"cursor": "1", "revisions": [{"proposalId": "0000000000001", "revision": 1}]}]],
)
def test_원천이_없는_후보_wire는_빈_성공이나_추정_메타데이터로_채우지_않는다(changes: Any) -> None:
    case = _case(**({"proposal_changes": {EVAL_NOTE_ID: changes}} if changes is not None else {}))
    with pytest.raises(UnexpectedRequestError):
        _send_get(
            case,
            f"/internal/v2/notes/{EVAL_NOTE_ID}/query/proposal-candidates",
            {"candidateIds": "0000000000001", "candidateRevisions": "1", "limit": 1},
        )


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


def _edge(relation_id: str, source: str, target: str) -> dict[str, Any]:
    return {
        "id": relation_id,
        "source": {"type": "APPROVED", "itemId": source, "revision": 1},
        "target": {"type": "APPROVED", "itemId": target, "revision": 1},
    }


def _recorded(direction: str, *edges: dict[str, Any]) -> dict[str, Any]:
    ends = sorted({edge[end]["itemId"] for edge in edges for end in ("source", "target")})
    items = [{"reference": {"type": "APPROVED", "itemId": end, "revision": 1}} for end in ends]
    return {
        "path": "relations",
        "query": {"itemId": ["0ITEM0000000A"], "direction": direction, "hops": "1"},
        "data": {
            "approvalVersion": 7,
            "items": items,
            "relations": list(edges),
            "truncated": False,
        },
    }


def _graph(case: ChatCase, direction: str) -> dict[str, Any]:
    params = {"itemId": "0ITEM0000000A", "direction": direction, "hops": 1}
    data: dict[str, Any] = _send_get(case, f"{_KNOWLEDGE}/relations", params).json()["data"]
    return data


def test_방향이_BOTH_면_녹음된_나가는_관계와_들어오는_관계를_합친다() -> None:
    """모델이 BOTH 로 불렀다고 녹음이 있는 시작 항목을 없다고 하면 거짓 부재입니다(chain2-pricing)."""
    out = _recorded("OUTGOING", _edge("R1", "0ITEM0000000A", "0ITEM0000000B"))
    into = _recorded("INCOMING", _edge("R2", "0ITEM0000000C", "0ITEM0000000A"))

    data = _graph(_case(knowledge=[out, into]), "BOTH")

    assert ([each["id"] for each in data["relations"]], len(data["items"])) == (["R1", "R2"], 3)


def test_녹음과_다른_한_방향이면_그_방향의_관계만_남긴다() -> None:
    out = _recorded("OUTGOING", _edge("R1", "0ITEM0000000A", "0ITEM0000000B"))

    data = _graph(_case(knowledge=[out]), "INCOMING")

    assert (data["relations"], data["items"]) == ([], [])


def test_시작_항목이_여럿이면_그중_하나를_덮는_녹음도_합친다() -> None:
    """모델이 녹음된 시작 항목에 다른 항목을 더해 부르면 NOT_FOUND 로 거짓 부재가 됐습니다(incoming-task-completed)."""
    into = _recorded("INCOMING", _edge("R1", "0ITEM0000000B", "0ITEM0000000A"))
    params = {"itemId": ["0ITEM0000000B", "0ITEM0000000A"], "direction": "INCOMING", "hops": 1}

    data = _send_get(_case(knowledge=[into]), f"{_KNOWLEDGE}/relations", params).json()["data"]

    assert [each["id"] for each in data["relations"]] == ["R1"]


def test_녹음된_끝점을_frontier_로_읽으면_그_항목에_닿는_관계로_답한다() -> None:
    """두 단계 탐색은 첫 단계의 끝점을 다시 읽습니다. 서버는 그 항목의 관계를 주는데 대역이
    `NOT_FOUND` 로 답해 탐색 전체가 실패했습니다(knowledge-map-two-hops)."""
    out = _recorded("OUTGOING", _edge("R1", "0ITEM0000000A", "0ITEM0000000B"))
    params = {"itemId": "0ITEM0000000B", "direction": "BOTH", "hops": 1}

    data = _send_get(_case(knowledge=[out]), f"{_KNOWLEDGE}/relations", params).json()["data"]

    assert [each["id"] for each in data["relations"]] == ["R1"]


def test_녹음에_없는_항목을_frontier_로_읽으면_여전히_찾지_못함으로_답한다() -> None:
    out = _recorded("OUTGOING", _edge("R1", "0ITEM0000000A", "0ITEM0000000B"))
    params = {"itemId": "0ITEM0000000Z", "direction": "BOTH", "hops": 1}

    assert _send_get(_case(knowledge=[out]), f"{_KNOWLEDGE}/relations", params).status_code == 404


def _graph_stub(item_id: str, other: str) -> dict[str, Any]:
    ref = {"type": "APPROVED", "revision": 1}
    relation = {
        "id": "0R1",
        "current": True,
        "source": ref | {"itemId": item_id},
        "target": ref | {"itemId": other},
        "kind": "REPLACES",
        "label": "대체",
        "reason": "r",
        "conditions": None,
        "evidence": [],
        "hop": 1,
    }
    items = [
        {"reference": ref | {"itemId": each}, "kind": "DECISION", "content": each, "current": True}
        for each in (item_id, other)
    ]
    data = {"approvalVersion": 7, "relations": [relation], "items": items}
    return {"path": "relations", "query": {"itemId": [item_id]}, "data": data}


def test_관계만_녹음된_항목의_상세는_녹음에서_서버_모양으로_엮어_답한다() -> None:
    """관계 조회만 녹음된 케이스에서 모델이 항목 상세로 관계를 읽으면 서버는 답하는데 대역이 `NOT_FOUND`
    로 답해 거짓 부재가 됐습니다(kind-refinement·stale-timeout)."""
    case = _case(knowledge=[_graph_stub("0I1", "0I2")])

    data = _send_get(case, f"{_KNOWLEDGE}/items/0I1").json()["data"]

    assert [r["target"]["itemId"] for r in data["relations"]["items"]] == ["0I2"]


def test_녹음에_없는_항목의_상세는_여전히_찾지_못함으로_답한다() -> None:
    case = _case(knowledge=[_graph_stub("0I1", "0I2")])

    assert _send_get(case, f"{_KNOWLEDGE}/items/0I9").status_code == 404


def _scoped(note_state: str | None) -> ChatCase:
    note = {
        "title": "출시 회의",
        "transcript": ["첫 말", "둘째 말", "셋째 말", "넷째 말"],
        "analysis": {"overview": "배포를 금요일로 정했다"},
    }
    return replace(_case(profile="note", note=note), note_state=note_state)


def test_회의_중_조건이면_범위_회의를_진행_중으로_준다() -> None:
    """상황 블록은 회의 중인데 노트가 끝난 회의로 오면 모델이 실제로는 없는 입력을 봅니다.
    전사는 자르지 않습니다. 전사 조회와 검색이 전부를 보여 줘서 여기만 자르면 도구마다 다릅니다."""
    body = _send_get(_scoped("meeting"), f"/internal/v1/notes/{EVAL_NOTE_ID}/context").json()[
        "data"
    ]

    assert (body["meetingStatus"], body["analysis"], len(body["transcript"])) == (
        "IN_PROGRESS",
        None,
        4,
    )


def test_회의_중_조건이면_목록도_진행_중이다() -> None:
    """지도의 노트 목록과 상세가 다르면 같은 회의가 두 상태로 보입니다."""
    notes = _send_get(_scoped("meeting"), "/internal/v1/workspaces/0WS/notes").json()["data"][
        "notes"
    ]
    scoped = next(each for each in notes if each["noteId"] == EVAL_NOTE_ID)

    assert (scoped["meetingStatus"], scoped["hasAnalysis"]) == ("IN_PROGRESS", False)


def test_검토_조건은_노트를_그대로_준다() -> None:
    """검토 가능은 끝난 회의라 케이스 노트와 모순이 없습니다."""
    body = _send_get(_scoped("review"), f"/internal/v1/notes/{EVAL_NOTE_ID}/context").json()["data"]

    assert (body["meetingStatus"], body["analysis"] is not None, len(body["transcript"])) == (
        "ENDED",
        True,
        4,
    )


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("/internal/v1/workspaces/0WS/tasks/search", "tasks"),
        ("/internal/v1/workspaces/0WS/members", "members"),
        ("/internal/v1/workspaces/0WS/guests", "guests"),
        ("/internal/v1/workspaces/0WS/projects", "projects"),
        ("/internal/v1/workspaces/0WS/projects/0PR0JECT00001/tasks", "tasks"),
        ("/internal/v1/notes/0NOTE/agendas", "agendas"),
        ("/internal/v1/notes/0NOTE/meeting-review", "items"),
        ("/internal/v1/notes/0NOTE/meeting-review/summary", "topics"),
        ("/internal/v1/notes/0NOTE/tidy-status", "incompleteItems"),
    ],
)
def test_에이전트_읽기는_계약_모양의_빈_목록으로_답한다(path: str, field: str) -> None:
    response = _send_get(_case(), path, {"requestedBy": "0USER", "turnId": "t"})

    assert response.json()["data"][field] == []


def test_회의_검토_요약은_케이스_분석을_요약으로_준다() -> None:
    analysis = {
        "overview": "비용을 줄였습니다.",
        "decisions": "- 스테이징은 밤에 끈다",
        "actionItems": "",
    }
    case = _case(profile="note", note={"title": "t", "transcript": [], "analysis": analysis})

    path = f"/internal/v1/notes/{EVAL_NOTE_ID}/meeting-review/summary"
    data = _send_get(case, path, {"requestedBy": "0USER"}).json()["data"]

    assert (data["status"], data["headline"]["text"], data["lead"][0]["text"]) == (
        "SUCCEEDED",
        "비용을 줄였습니다.",
        "결정: 스테이징은 밤에 끈다",
    )


def test_에이전트_회의록_읽기는_케이스_제목을_준다() -> None:
    case = _case(profile="note", note={"title": "주간 회의", "transcript": []})

    response = _send_get(case, f"/internal/v1/notes/{EVAL_NOTE_ID}", {"requestedBy": "0USER"})

    assert response.json()["data"]["title"] == "주간 회의"


def test_프로젝트_목록은_케이스의_프로젝트를_싣는다() -> None:
    case = _case(projectIds=["0PR0JECT00001"])

    response = _send_get(case, "/internal/v1/workspaces/0WS/projects")

    assert [each["projectId"] for each in response.json()["data"]["projects"]] == ["0PR0JECT00001"]


def test_에이전트_쓰기는_실행하지_않고_거절한다() -> None:
    transport = context_transport(_case(), [], line_interval_ms=30000)
    with httpx.Client(transport=transport, base_url="http://server") as client:
        response = client.patch(
            "/internal/v1/workspaces/0WS/tasks/batch",
            params={"approvalId": "A", "requestedBy": "U"},
            json={},
        )

    assert (response.status_code, response.json()["error"]["code"]) == (
        403,
        "AGENT_APPROVAL_INVALID",
    )


def test_기존_워크스페이스_회의록_목록은_그대로다() -> None:
    response = _send_get(_case(), "/internal/v1/workspaces/0WS/notes")

    assert "notes" in response.json()["data"]


_IDS = {"workspaceId": "0WS0000000001", "noteId": EVAL_NOTE_ID, "projectId": "0PR0JECT00001"}


def _filled(route: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda found: _IDS[found.group(1)], route)


def test_대역이_답하는_에이전트_읽기_경로는_계약의_GET_이다() -> None:
    paths = read_contract("contracts/specs/openapi3-server.yml")["paths"]

    assert [each for each in AGENT_READ_ROUTES if "get" not in paths.get(each, {})] == []


@pytest.mark.parametrize("route", AGENT_READ_ROUTES)
def test_대역은_에이전트_읽기_경로마다_답한다(route: str) -> None:
    response = _send_get(_case(), _filled(route))

    assert response.status_code == 200


def test_ai_가_부르는_에이전트_읽기는_대역이_전부_답한다() -> None:
    called = {contract_path(each.path) for each in READS}

    assert called - set(AGENT_READ_ROUTES) == set()
