import hashlib
import json
from pathlib import Path

import httpx

from heymoa.application.dto.action_context import ActionContextQuery
from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.action_context import ReadActionContext
from heymoa.infrastructure.server.action_context import HttpActionContextReader

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures/action_context"
REQUEST = json.loads((FIXTURES / "request.json").read_bytes())
RESPONSE_SHA256 = "7d4e18047c1214efdda440e1d9344f061825e27c20de97bee21052ec28e9c63e"


def query() -> ActionContextQuery:
    # 요청 원문은 한도를 생략했으므로 서버 ActionContextRequest 의 기본값을 그대로 씁니다.
    q = REQUEST["query"]
    return ActionContextQuery(
        KnowledgeReader(parse_tsid(q["workspaceId"]), parse_tsid(q["requestedBy"])),
        parse_tsid(q["projectId"]),
        parse_tsid(REQUEST["path"].split("/")[4]),
        ReviewReference(parse_tsid(REQUEST["path"].split("/")[6]), int(q["revision"])),
        surrounding_segments=2,
        max_segments=40,
        max_history=1,
        max_characters=20_000,
    )


async def test_서버_export_응답을_원문_그대로_소비합니다() -> None:
    body = (FIXTURES / "response.json").read_bytes()
    assert hashlib.sha256(body).hexdigest() == RESPONSE_SHA256
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(REQUEST["status"], content=body)

    async with httpx.AsyncClient(
        base_url="https://server", transport=httpx.MockTransport(respond)
    ) as client:
        result = await ReadActionContext(HttpActionContextReader(client, "t")).read(query())

    assert calls[0].url.path == REQUEST["path"]
    assert {k: v for k, v in calls[0].url.params.items() if k in REQUEST["query"]} == REQUEST[
        "query"
    ]
    assert result.review_revision == 1 and result.item.reference.revision == 2
    assert (result.history, result.meeting_time, result.truncated) == (None, None, False)
    assert (result.assignee_text, result.due_text) == (None, None)
    assert [u.sequence for u in result.utterances] == [3, 4, 5, 6, 7]
    assert [s.id for s in result.speakers] == ["S1", "S2", "S3"]
    bindings = result.bindings or ()
    # 같은 S1 이 발화별로 다른 참여자(계정·게스트)에 묶여 있고, S2 는 참여자 없이 확정, S3 는 미확정입니다.
    assert [
        (b.speaker_label, b.confirmed, b.participant_id is None, b.user_id is None)
        for b in bindings
    ] == [
        ("S1", True, False, False),
        ("S1", True, False, False),
        ("S1", True, False, True),
        ("S2", True, True, True),
        ("S3", False, True, True),
    ]
    assert len({b.participant_id for b in bindings[:3]}) == 2
