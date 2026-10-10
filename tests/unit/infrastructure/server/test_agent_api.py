"""에이전트 내부 경로 어댑터: 쿼리를 싣고, 봉투를 풀고, 오류 코드를 우리 실패로 옮깁니다."""

from typing import Any

import httpx
import pytest

from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.server.agent_api import AgentApi, AgentApiError, AgentApiFailure

TURN = ChatTurn(
    chat_id="chat-1",
    message="할 일 바꿔 줘",
    workspace_id="0WS0000000001",
    requested_by_user_id="0USER00000001",
    turn_id="0TURN00000001",
)


def _api(handler: Any) -> AgentApi:
    client = httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler))
    return AgentApi(client, "token", None)


def _ok(data: Any) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _error(status: int, code: str) -> httpx.Response:
    return httpx.Response(
        status, json={"success": False, "data": None, "error": {"code": code, "message": "거절"}}
    )


async def test_읽기는_요청자와_턴을_쿼리에_싣습니다() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok({"tasks": []})

    await _api(handler).read(
        "/internal/v1/workspaces/{workspace_id}/tasks/search", TURN, overdue=True
    )

    assert dict(seen[0].url.params) == {
        "requestedBy": "0USER00000001",
        "turnId": "0TURN00000001",
        "overdue": "true",
    }


async def test_쓰기는_승인과_요청자를_쿼리에_싣고_대상을_돌려줍니다() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok({"data": {}, "target": {"kind": "TASK", "id": "T1"}, "overwritten": ["due"]})

    outcome = await _api(handler).write(
        "PUT", "/internal/v1/x", TURN, {}, "0APPROVAL0001", {"a": 1}
    )

    assert (dict(seen[0].url.params), outcome.target_kind, outcome.overwritten) == (
        {"approvalId": "0APPROVAL0001", "requestedBy": "0USER00000001"},
        "TASK",
        ("due",),
    )


async def test_일괄_응답은_항목별_결과를_돌려줍니다() -> None:
    items = [{"status": 200, "body": {}}, {"status": 404, "body": {}}]

    outcome = await _api(lambda request: _ok({"items": items})).write(
        "POST", "/internal/v1/x", TURN, {}, "0APPROVAL0001", {"items": []}
    )

    assert len(outcome.items) == 2


@pytest.mark.parametrize(
    ("response", "failure"),
    [
        (_error(403, "AGENT_SCOPE_DENIED"), AgentApiFailure.SCOPE_DENIED),
        (_error(403, "AGENT_APPROVAL_INVALID"), AgentApiFailure.APPROVAL_INVALID),
        (_error(429, "NOTE_RESULT_MAIL_RATE_LIMITED"), AgentApiFailure.MAIL_LIMIT),
        (_error(404, "WORKSPACE_NOT_FOUND"), AgentApiFailure.SCOPE_DENIED),
        (_error(404, "TASK_NOT_FOUND"), AgentApiFailure.NOT_FOUND),
        (_error(400, "BAD_REQUEST"), AgentApiFailure.INVALID_REQUEST),
        (_error(409, "MEETING_REVIEW_CONFIRMED"), AgentApiFailure.REFUSED),
        (httpx.Response(503, text="down"), AgentApiFailure.UNAVAILABLE),
        (httpx.Response(200, text="not json"), AgentApiFailure.INVALID_RESPONSE),
    ],
)
async def test_실패는_우리_말로_옮깁니다(
    response: httpx.Response, failure: AgentApiFailure
) -> None:
    with pytest.raises(AgentApiError) as raised:
        await _api(lambda request: response).write("PUT", "/x", TURN, {}, "0APPROVAL0001", None)

    assert raised.value.failure is failure


async def test_연결_실패는_사용_불가입니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(AgentApiError) as raised:
        await _api(handler).read("/x", TURN)

    assert raised.value.failure is AgentApiFailure.UNAVAILABLE


@pytest.mark.parametrize(
    "note_id", ["../../callbacks/x", "%2e%2e", "0N0TE0000001?x=", "0N0TE/0000001", "", None]
)
async def test_모양이_틀린_경로_id_는_보내지_않는다(note_id: object) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok({})

    with pytest.raises(AgentApiError) as raised:
        await _api(handler).write(
            "PATCH", "/internal/v1/notes/{note_id}", TURN, {"note_id": note_id}, "0APPROVAL0001", {}
        )

    assert (seen, raised.value.failure) == ([], AgentApiFailure.INVALID_REQUEST)


async def test_화자_라벨은_라벨_모양만_받는다() -> None:
    with pytest.raises(AgentApiError):
        await _api(lambda request: _ok({})).read(
            "/internal/v1/notes/{note_id}/speakers/{label}",
            TURN,
            {"note_id": "0N0TE00000001", "label": "a/../b"},
        )


async def test_워크스페이스는_모델_인자가_아니라_턴에서_채운다() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok({})

    await _api(handler).read(
        "/internal/v1/workspaces/{workspace_id}/members", TURN, {"workspace_id": "0OTHERWS00001"}
    )

    assert seen[0].url.path == "/internal/v1/workspaces/0WS0000000001/members"


async def test_턴이_없다는_404는_대상_없음이_아니라_턴_끝남이다() -> None:
    """server 읽기·쓰기 가드는 살아 있는 턴이 아니면 `AGENT_CHAT_TURN_NOT_FOUND` 404 로 답합니다."""
    with pytest.raises(AgentApiError) as raised:
        await _api(lambda request: _error(404, "AGENT_CHAT_TURN_NOT_FOUND")).read(
            "/internal/v1/workspaces/{workspace_id}/members", TURN
        )

    assert raised.value.failure is AgentApiFailure.TURN_GONE
