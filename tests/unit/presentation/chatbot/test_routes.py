"""채팅·승인 엔드포인트. **둘 다 `202` 로 끊습니다.**

프레임은 응답이 아니라 턴 스트림으로 나갑니다. 그래서 검증(400·404·503)은 전부 `202` 전이고,
`202` 뒤에 라우트가 하는 일은 없습니다.
"""

import asyncio
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa.application.dto.turn_events import TextDelta, TurnFinished
from heymoa.application.services.turn_runs import TurnRuns
from heymoa.domain.exceptions import ApprovalNotFoundError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalResolution
from heymoa.presentation.schemas.events import entry_of
from tests.doubles.app import app_with
from tests.doubles.ports import Stream
from tests.factories.chat import CHAT_ID, NOTE_ID, WORKSPACE_ID

APPROVAL_ID = "0K9GVJT2C4Q7F"
TURN_ID = "0K9TURN000001"
APPROVALS = f"/internal/v1/agent-chats/{CHAT_ID}/approvals/{APPROVAL_ID}/resolve"
MESSAGES = f"/internal/v1/agent-chats/{CHAT_ID}/messages"


class _Chat:
    """채팅 서비스 자리입니다. 사건 둘을 내고 끝냅니다."""

    def __init__(self, pending: str | None = APPROVAL_ID) -> None:
        self.turns: list[Any] = []
        self.resolutions: list[ApprovalResolution] = []
        self._pending = pending

    def __call__(self, turn: Any, credentials: Any, resume: Any = None) -> Any:
        self.turns.append(turn)

        async def events() -> Any:
            yield TextDelta("가")
            yield TurnFinished("m", "가")

        return events()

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
        "turnId": TURN_ID,
    }


def _decision(value: str = "APPROVED") -> dict[str, Any]:
    """재개도 범위와 자격 증명을 다시 실어 옵니다. 붙잡아 둔 것이 하나도 없습니다."""
    return {"decision": value, **_message()}


@pytest.fixture
def chat() -> _Chat:
    return _Chat()


@pytest.fixture
def stream() -> Stream:
    return Stream()


@pytest.fixture
def turns(stream: Stream) -> TurnRuns:
    return TurnRuns(stream, entry_of, turn_timeout_seconds=60.0)


async def test_메시지_응답이_202이고_본문이_없다(chat: _Chat, turns: TurnRuns) -> None:
    response = await _post(app_with(chat=chat, turns=turns), MESSAGES, _message())

    assert (response.status_code, response.content) == (202, b"")


async def test_202_뒤에_프레임이_그_턴의_스트림에_쓰인다(
    chat: _Chat, turns: TurnRuns, stream: Stream
) -> None:
    """응답이 먼저이고 프레임은 뒤입니다. 응답 시점에는 스트림이 비어 있어도 됩니다."""
    await _post(app_with(chat=chat, turns=turns), MESSAGES, _message())
    await turns.drain()

    assert stream.names(TURN_ID) == ["token", "message_end"]


async def test_turnId_가_비면_400이고_턴을_안_돌린다(chat: _Chat, turns: TurnRuns) -> None:
    """스트림 키를 못 만듭니다. eval 은 이 엔드포인트를 안 탑니다."""
    response = await _post(app_with(chat=chat, turns=turns), MESSAGES, {**_message(), "turnId": ""})

    assert response.status_code == 400 and chat.turns == []


async def test_승인_응답이_202다(chat: _Chat, turns: TurnRuns) -> None:
    response = await _post(app_with(chat=chat, turns=turns), APPROVALS, _decision())

    assert response.status_code == 202


async def test_승인_결정이_서비스로_그대로_간다(chat: _Chat, turns: TurnRuns) -> None:
    await _post(app_with(chat=chat, turns=turns), APPROVALS, _decision("REJECTED"))

    assert chat.resolutions == [ApprovalResolution(APPROVAL_ID, ApprovalDecision.REJECTED)]


async def test_재개도_범위를_실어_나른다(chat: _Chat, turns: TurnRuns) -> None:
    """1차 태스크가 끝나서 범위를 기억하는 자리가 없습니다. 안 실으면 재개가 무범위로 돕니다."""
    await _post(app_with(chat=chat, turns=turns), APPROVALS, _decision())

    assert chat.turns[0].note_ids == (NOTE_ID,)


async def test_재개는_같은_턴의_스트림에_이어_쓴다(
    chat: _Chat, turns: TurnRuns, stream: Stream
) -> None:
    await _post(app_with(chat=chat, turns=turns), APPROVALS, _decision())
    await turns.drain()

    assert stream.names(TURN_ID)[:1] == ["token"]


async def test_멈춰_선_자리가_다르면_404다(turns: TurnRuns) -> None:
    response = await _post(app_with(chat=_Chat(pending=None), turns=turns), APPROVALS, _decision())

    assert response.status_code == 404


async def test_그_404는_태스크를_안_만든다(turns: TurnRuns, stream: Stream) -> None:
    """**`202` 전에 판정합니다.** 뒤로 밀리면 멈춰 있지 않은 자리에 답을 던져 실행이 다시 돕니다."""
    await _post(app_with(chat=_Chat(pending=None), turns=turns), APPROVALS, _decision())
    await turns.drain()

    assert stream.entries == []


async def test_404_본문이_계약의_형식이다(turns: TurnRuns) -> None:
    """**계약이 404를 `{code, message}`로 정했습니다.** FastAPI 기본 `{detail}`이면
    server가 이 엔드포인트의 에러 모델대로 파싱하지 못합니다."""
    response = await _post(app_with(chat=_Chat(pending=None), turns=turns), APPROVALS, _decision())

    assert set(response.json()) == {"code", "message"}


async def test_404의_코드가_NOT_FOUND다(turns: TurnRuns) -> None:
    response = await _post(app_with(chat=_Chat(pending=None), turns=turns), APPROVALS, _decision())

    assert response.json()["code"] == "NOT_FOUND"


async def test_모르는_결정은_400이다(chat: _Chat, turns: TurnRuns) -> None:
    """승인인지 거절인지 모른 채 도구를 실행하면 안 됩니다."""
    response = await _post(app_with(chat=chat, turns=turns), APPROVALS, _decision("MAYBE"))

    assert response.status_code == 400


async def test_결정만_보내면_400이다(chat: _Chat, turns: TurnRuns) -> None:
    """재개도 워크스페이스가 있어야 경계를 판정합니다. 없으면 태스크를 안 만듭니다."""
    response = await _post(app_with(chat=chat, turns=turns), APPROVALS, {"decision": "APPROVED"})

    assert response.status_code == 400 and chat.resolutions == []


async def test_경로의_chat_id가_턴에_실린다(chat: _Chat, turns: TurnRuns) -> None:
    """**checkpoint의 thread 키입니다.** 본문에서 받으면 요청자가 남의 대화를 이어붙입니다."""
    await _post(app_with(chat=chat, turns=turns), MESSAGES, _message())

    assert chat.turns[0].chat_id == CHAT_ID


async def test_잘못된_요청은_턴을_안_돌린다(chat: _Chat, turns: TurnRuns) -> None:
    response = await _post(app_with(chat=chat, turns=turns), MESSAGES, {"message": ""})

    assert response.status_code == 400 and chat.turns == []


@pytest.mark.parametrize(
    ("path", "body"),
    [(MESSAGES, _message()), (APPROVALS, _decision())],
    ids=["messages", "resolve"],
)
async def test_종료_중이면_503이다(
    chat: _Chat, turns: TurnRuns, path: str, body: dict[str, Any]
) -> None:
    """uvicorn 이 소켓을 닫은 뒤의 틈입니다. server 는 이것을 `UPSTREAM_ERROR` 로 굳힙니다."""
    draining = asyncio.create_task(turns.drain())
    await asyncio.sleep(0)

    response = await _post(app_with(chat=chat, turns=turns), path, body)
    await draining

    assert (response.status_code, response.json()["code"]) == (503, "DRAINING")


@pytest.mark.parametrize(
    ("path", "body"),
    [(MESSAGES, _message()), (APPROVALS, _decision())],
    ids=["messages", "resolve"],
)
async def test_자리가_없으면_429_CAPACITY와_다시_시도_시각이다(
    chat: _Chat, stream: Stream, path: str, body: dict[str, Any]
) -> None:
    """5xx 가 아니어야 Service Connect 가 바쁜 태스크를 아픈 태스크로 빼지 않습니다."""
    turns = TurnRuns(
        stream, entry_of, turn_timeout_seconds=60.0, capacity=1, admission_wait=0.0, retry_after=10
    )

    async def long() -> Any:
        await asyncio.sleep(0.3)
        yield TurnFinished("m", "가")

    await turns.admit(long(), turn_id="0K9TURN000009", chat_id="0K9CHAT000009")

    response = await _post(app_with(chat=chat, turns=turns), path, body)

    assert (response.status_code, response.json()["code"]) == (429, "CAPACITY")
    assert response.headers["retry-after"] == "10"
    while turns.running:  # noqa: ASYNC110
        await asyncio.sleep(0.01)
