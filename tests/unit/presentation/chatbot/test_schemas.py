"""채팅 요청의 wire 포맷.

**헤더가 나가기 전이라 400을 낼 수 있는 마지막 자리입니다.** 여기서 안 막으면 근거 없는
답이 SSE로 나가고 server 로그에는 정상 턴으로 남습니다.

`toolCredentials`는 이 모델이 마지막으로 문자열로 보는 자리입니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.domain.entities.chat import ChatKind, ChatScope
from heymoa.presentation.schemas.chat import AgentChatMessageRequest, ResolveToolApprovalRequest

CHAT_ID = "0K9GVJT2C4Q2A"
WORKSPACE_ID = "01JWORKSPACE1"
NOTE_ID = "01JKLMNOPQRST"

TOKEN = "lin_api_not-a-secret"  # noqa: S105 — 테스트용 자리표시자입니다


def _request(**overrides: object) -> AgentChatMessageRequest:
    return AgentChatMessageRequest.model_validate(
        {
            "message": "지난주 배포 얘기 정리해 줘",
            "scope": "workspace",
            "workspaceId": WORKSPACE_ID,
            **overrides,
        }
    )


def test_계약_표기로_받는다() -> None:
    """server가 보내는 것은 camelCase입니다. 필드 이름으로만 받으면 전부 거절됩니다."""
    assert _request().workspace_id == WORKSPACE_ID


def test_빈_메시지는_거절한다() -> None:
    """물어본 것이 없는데 모델을 부르면 답이 아무 근거 없이 나옵니다."""
    with pytest.raises(ValidationError):
        _request(message="")


def test_workspace_id가_없으면_거절한다() -> None:
    """**계약은 optional로 두지만 우리는 없으면 못 돕니다.**

    경계 판정(`WorkspaceNotes.allows`)이 이 값으로 이뤄집니다. 비면 남의 노트를 막을
    근거가 없어서, 열어두는 대신 거절합니다.
    """
    with pytest.raises(ValidationError, match="workspaceId"):
        _request(workspaceId="")


def test_note_대화인데_노트가_없으면_거절한다() -> None:
    """판정은 `ChatTurn`이 갖습니다. 두 곳에 두면 갈라집니다."""
    with pytest.raises(ValueError, match="note_id"):
        _request(scope="note").to_turn(CHAT_ID)


def test_계약에_없는_필드는_거절한다() -> None:
    """`extra="forbid"`가 없으면 오타 난 필드가 조용히 무시되고 기본값으로 돕니다."""
    with pytest.raises(ValidationError):
        _request(unknownField="값")


def test_기본_종류는_개인_챗봇이다() -> None:
    """공유 챗봇이 붙기 전까지 개인 챗봇만 옵니다. 필수로 하면 지금 도는 요청이 깨집니다."""
    assert _request().chat_kind is ChatKind.PERSONAL


def test_턴으로_옮길_때_값이_안_새어_나간다() -> None:
    request = _request(scope="note", noteId=NOTE_ID, requestedBy="민수")

    turn = request.to_turn(CHAT_ID)

    assert (turn.chat_id, turn.scope, turn.note_id, turn.requested_by) == (
        CHAT_ID,
        ChatScope.NOTE,
        NOTE_ID,
        "민수",
    )


def test_자격증명은_값이_아니라_이름만_드러낸다() -> None:
    """**로그에 한 번 찍히면 회수할 방법이 없습니다.**"""
    credentials = _request(toolCredentials={"linear": TOKEN}).credentials()

    assert TOKEN not in repr(credentials)


def test_자격증명은_꺼내면_원문이다() -> None:
    credentials = _request(toolCredentials={"linear": TOKEN}).credentials()

    assert credentials.values["linear"] == TOKEN


def test_승인_결정은_계약의_값만_받는다() -> None:
    """모르는 값을 통과시키면 승인인지 거절인지 모른 채 도구를 실행하게 됩니다."""
    with pytest.raises(ValidationError):
        ResolveToolApprovalRequest.model_validate({"decision": "MAYBE"})
