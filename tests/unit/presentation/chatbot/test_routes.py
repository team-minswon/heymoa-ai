"""채팅·승인 엔드포인트. **응답이 SSE라 실패를 상태 코드로 못 알립니다.**

메시지 쪽은 헤더가 나간 뒤라 스트림 안에서 끝내고, 승인 쪽은 보통 요청이라 계약의
상태 코드와 본문 형식을 지켜야 합니다.
"""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.presentation.sse import MEDIA_TYPE
from tests.doubles.app import Approve, app_with
from tests.factories.chat import CHAT_ID, NOTE_ID, WORKSPACE_ID

APPROVAL_ID = "0K9GVJT2C4Q7F"
APPROVALS = f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{APPROVAL_ID}"
MESSAGES = f"/internal/v1/agent-chats/{CHAT_ID}/messages"


class _Missing(Approve):
    """스트림이 이미 끝났거나 대기 시간이 지난 승인입니다."""

    async def __call__(self, chat_id: str, approval_id: str, decision: ApprovalDecision) -> None:
        raise ApprovalNotFoundError("기다리는 승인이 없습니다")


class _Stream:
    """채팅 서비스 자리입니다. 사건을 안 내고 바로 끝냅니다."""

    def __init__(self) -> None:
        self.turns: list[Any] = []

    def __call__(self, turn: Any, credentials: Any) -> Any:
        self.turns.append(turn)

        async def empty() -> Any:
            return
            yield

        return empty()


async def _post(app: Any, path: str, json: dict[str, Any]) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        return await client.post(path, json=json)


async def test_승인을_중계하면_204다() -> None:
    """**도구 실행을 기다리지 않습니다.** 결과는 열려 있는 SSE로 갑니다."""
    response = await _post(app_with(), APPROVALS, {"decision": "APPROVED"})

    assert response.status_code == 204


async def test_승인_결정이_서비스로_그대로_간다() -> None:
    approve = Approve()

    await _post(app_with(approve=approve), APPROVALS, {"decision": "REJECTED"})

    assert approve.decisions == [(CHAT_ID, APPROVAL_ID, ApprovalDecision.REJECTED)]


async def test_없는_승인은_404다() -> None:
    response = await _post(app_with(approve=_Missing()), APPROVALS, {"decision": "APPROVED"})

    assert response.status_code == 404


async def test_404_본문이_계약의_형식이다() -> None:
    """**계약이 404를 `{code, message}`로 정했습니다.** FastAPI 기본 `{detail}`이면
    server가 이 엔드포인트의 에러 모델대로 파싱하지 못합니다."""
    response = await _post(app_with(approve=_Missing()), APPROVALS, {"decision": "APPROVED"})

    assert set(response.json()) == {"code", "message"}


async def test_404의_코드가_NOT_FOUND다() -> None:
    response = await _post(app_with(approve=_Missing()), APPROVALS, {"decision": "APPROVED"})

    assert response.json()["code"] == "NOT_FOUND"


async def test_모르는_결정은_400이다() -> None:
    """승인인지 거절인지 모른 채 도구를 실행하면 안 됩니다."""
    response = await _post(app_with(), APPROVALS, {"decision": "MAYBE"})

    assert response.status_code == 400


@pytest.fixture
def chat() -> _Stream:
    return _Stream()


def _message() -> dict[str, Any]:
    return {
        "message": "지난주 배포 얘기 정리해 줘",
        "scope": "note",
        "workspaceId": WORKSPACE_ID,
        "noteId": NOTE_ID,
    }


async def test_메시지_응답이_SSE다(chat: _Stream) -> None:
    response = await _post(app_with(chat=chat), MESSAGES, _message())

    assert response.headers["content-type"].startswith(MEDIA_TYPE)


async def test_버퍼링을_끄라고_알린다(chat: _Stream) -> None:
    """프록시가 버퍼링하면 토큰이 한꺼번에 도착해 스트리밍의 뜻이 없어집니다."""
    response = await _post(app_with(chat=chat), MESSAGES, _message())

    assert response.headers["x-accel-buffering"] == "no"


async def test_경로의_chat_id가_턴에_실린다(chat: _Stream) -> None:
    """**checkpoint의 thread 키입니다.** 본문에서 받으면 요청자가 남의 대화를 이어붙입니다."""
    await _post(app_with(chat=chat), MESSAGES, _message())

    assert chat.turns[0].chat_id == CHAT_ID


async def test_잘못된_요청은_스트림을_안_연다(chat: _Stream) -> None:
    """**헤더가 나가기 전이라 400을 낼 수 있는 마지막 자리입니다.**"""
    response = await _post(app_with(chat=chat), MESSAGES, {"message": "", "scope": "note"})

    assert response.status_code == 400 and chat.turns == []
