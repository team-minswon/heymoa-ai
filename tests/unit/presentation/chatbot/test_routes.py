"""채팅·승인 엔드포인트. **둘 다 SSE로 답합니다.**

승인도 이제 스트림입니다 — 1차가 승인 카드로 끝났으니 나머지 절반이 이 응답으로 옵니다.
그래서 판정은 **헤더가 나가기 전에** 끝나야 합니다. 그 뒤에는 404를 낼 방법이 없습니다.
"""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalResolution
from heymoa.presentation.sse import MEDIA_TYPE
from tests.doubles.app import app_with
from tests.factories.chat import CHAT_ID, NOTE_ID, WORKSPACE_ID

APPROVAL_ID = "0K9GVJT2C4Q7F"
APPROVALS = f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{APPROVAL_ID}/resolve"
MESSAGES = f"/internal/v1/agent-chats/{CHAT_ID}/messages"


class _Stream:
    """채팅 서비스 자리입니다. 사건을 안 내고 바로 끝냅니다."""

    def __init__(self, pending: str | None = APPROVAL_ID) -> None:
        self.turns: list[Any] = []
        self.resolutions: list[ApprovalResolution] = []
        self._pending = pending

    def __call__(self, turn: Any, credentials: Any, resume: Any = None) -> Any:
        self.turns.append(turn)

        async def empty() -> Any:
            return
            yield

        return empty()

    async def resolve_approval(self, turn: Any, credentials: Any, resolution: Any) -> Any:
        if self._pending != resolution.approval_id:
            raise ApprovalNotFoundError(resolution.approval_id)
        self.resolutions.append(resolution)
        return self(turn, credentials, resolution)


async def _post(app: Any, path: str, json: dict[str, Any]) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        return await client.post(path, json=json)


def _message() -> dict[str, Any]:
    return {
        "message": "지난주 배포 얘기 정리해 줘",
        "workspaceId": WORKSPACE_ID,
        "noteIds": [NOTE_ID],
    }


def _decision(value: str = "APPROVED") -> dict[str, Any]:
    """재개도 범위와 자격 증명을 다시 실어 옵니다. 붙잡아 둔 것이 하나도 없습니다."""
    return {"decision": value, **_message()}


@pytest.fixture
def chat() -> _Stream:
    return _Stream()


async def test_승인_응답이_SSE다(chat: _Stream) -> None:
    """204가 아닙니다. 나머지 절반이 이 응답으로 옵니다."""
    response = await _post(app_with(chat=chat), APPROVALS, _decision())

    assert response.headers["content-type"].startswith(MEDIA_TYPE)


async def test_승인_결정이_서비스로_그대로_간다(chat: _Stream) -> None:
    await _post(app_with(chat=chat), APPROVALS, _decision("REJECTED"))

    assert chat.resolutions == [ApprovalResolution(APPROVAL_ID, ApprovalDecision.REJECTED)]


async def test_재개도_범위를_실어_나른다(chat: _Stream) -> None:
    """1차 스트림이 끝나서 범위를 기억하는 자리가 없습니다. 안 실으면 재개가 무범위로 돕니다."""
    await _post(app_with(chat=chat), APPROVALS, _decision())

    assert chat.turns[0].note_ids == (NOTE_ID,)


async def test_멈춰_선_자리가_다르면_404다() -> None:
    response = await _post(app_with(chat=_Stream(pending=None)), APPROVALS, _decision())

    assert response.status_code == 404


async def test_그_404가_스트림을_안_연다() -> None:
    """**헤더가 나가기 전에 판정해야 합니다.** 뒤로 밀리면 200 SSE 안에서 error로 끝납니다."""
    response = await _post(app_with(chat=_Stream(pending=None)), APPROVALS, _decision())

    assert not response.headers["content-type"].startswith(MEDIA_TYPE)


async def test_404_본문이_계약의_형식이다() -> None:
    """**계약이 404를 `{code, message}`로 정했습니다.** FastAPI 기본 `{detail}`이면
    server가 이 엔드포인트의 에러 모델대로 파싱하지 못합니다."""
    response = await _post(app_with(chat=_Stream(pending=None)), APPROVALS, _decision())

    assert set(response.json()) == {"code", "message"}


async def test_404의_코드가_NOT_FOUND다() -> None:
    response = await _post(app_with(chat=_Stream(pending=None)), APPROVALS, _decision())

    assert response.json()["code"] == "NOT_FOUND"


async def test_모르는_결정은_400이다(chat: _Stream) -> None:
    """승인인지 거절인지 모른 채 도구를 실행하면 안 됩니다."""
    response = await _post(app_with(chat=chat), APPROVALS, _decision("MAYBE"))

    assert response.status_code == 400


async def test_결정만_보내면_400이다(chat: _Stream) -> None:
    """재개도 워크스페이스가 있어야 경계를 판정합니다. 없으면 스트림을 열지 않습니다."""
    response = await _post(app_with(chat=chat), APPROVALS, {"decision": "APPROVED"})

    assert response.status_code == 400 and chat.resolutions == []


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
    response = await _post(app_with(chat=chat), MESSAGES, {"message": ""})

    assert response.status_code == 400 and chat.turns == []
