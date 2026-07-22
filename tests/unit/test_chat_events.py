"""SSE 이벤트가 계약을 지키는지. schemathesis가 스트림을 못 보므로 여기가 유일한 강제 지점입니다."""

import json

import pytest
from pydantic import TypeAdapter, ValidationError

from heymoa_ai.presentation.schemas.agent_chats import AgentChatMessageRequest
from heymoa_ai.presentation.schemas.chat_events import (
    AnyChatEvent,
    ChatEvent,
    ErrorEvent,
    MessageEnd,
    MessageStart,
    Token,
    ToolApprovalRequest,
    ToolApprovalResolved,
    ToolCallResult,
    ToolCallStart,
    to_sse,
)

pytestmark = pytest.mark.unit

CHAT_ID = "0K9GVJT2C4Q2A"
"""**13자 TSID입니다.** server가 실제로 보내는 값이라 `UUID`로 두면 첫 요청에서 파싱이 터집니다."""
MESSAGE_ID = "0K9GVJT2C4Q2B"


def test_계약의_여덟_이벤트가_전부_있다() -> None:
    names = {
        e.model_fields["event"].default
        for e in (
            MessageStart,
            Token,
            ToolCallStart,
            ToolApprovalRequest,
            ToolApprovalResolved,
            ToolCallResult,
            MessageEnd,
            ErrorEvent,
        )
    }
    assert names == {
        "message_start",
        "token",
        "tool_call_start",
        "tool_approval_request",
        "tool_approval_resolved",
        "tool_call_result",
        "message_end",
        "error",
    }


def test_sse_프레임은_event와_data_두_줄이다() -> None:
    frame = to_sse(Token(delta="안녕"))
    assert frame == 'event: token\ndata: {"delta":"안녕"}\n\n'


def test_선택_필드는_없으면_직렬화에서_빠진다() -> None:
    frame = to_sse(ToolCallResult(toolCallId="c1", status="success"))
    data = json.loads(frame.split("data: ")[1])
    assert data == {"toolCallId": "c1", "status": "success"}


def test_계약에_없는_필드는_거부한다() -> None:
    with pytest.raises(ValidationError):
        Token(delta="x", extra="계약에 없다")  # type: ignore[call-arg]


def test_status는_success와_error만_받는다() -> None:
    with pytest.raises(ValidationError):
        ToolCallResult(toolCallId="c1", status="pending")  # type: ignore[arg-type]


def test_event_이름으로_역직렬화된다() -> None:
    adapter: TypeAdapter[AnyChatEvent] = TypeAdapter(ChatEvent)
    parsed = adapter.validate_python(
        {"event": "message_end", "messageId": MESSAGE_ID, "content": "완성된 응답"}
    )
    assert isinstance(parsed, MessageEnd)
    assert parsed.content == "완성된 응답"


def test_13자_TSID를_id로_받는다() -> None:
    """계약이 `type: string`이고 server가 TSID를 보냅니다. UUID를 강제하면 여기서 죽습니다."""
    event = MessageStart(chatId=CHAT_ID, messageId=MESSAGE_ID)

    assert json.loads(to_sse(event).split("data: ")[1])["chatId"] == CHAT_ID


def test_정상_스트림은_message_start로_열고_message_end로_닫는다() -> None:
    stream: list[AnyChatEvent] = [
        MessageStart(chatId=CHAT_ID, messageId=MESSAGE_ID),
        Token(delta="Linear "),
        ToolCallStart(toolCallId="c1", tool="linear.create_issue", summary="이슈 생성 중"),
        ToolCallResult(toolCallId="c1", status="success", summary="APP-12 생성됨"),
        Token(delta="이슈를 만들었어."),
        MessageEnd(messageId=MESSAGE_ID, content="Linear 이슈를 만들었어."),
    ]
    frames = "".join(to_sse(e) for e in stream)
    assert frames.startswith("event: message_start\n")
    assert frames.rstrip().endswith(frames.rstrip().rsplit("event: message_end", 1)[1])
    # tool_call_start와 tool_call_result는 toolCallId로 짝을 이룹니다
    assert frames.count('"toolCallId":"c1"') == 2


def test_scope와_대상이_안_맞으면_거절한다() -> None:
    """헤더가 나가기 전이라 400을 낼 수 있는 마지막 자리입니다.

    안 막으면 `scope=note`인데 노트가 없는 요청이 통과해서 **근거 없는 답**이 나가고,
    server 로그에는 정상 턴으로 남습니다.
    """
    with pytest.raises(ValidationError):
        AgentChatMessageRequest(message="안녕하세요", scope="note", workspaceId="0WS")
    with pytest.raises(ValidationError):
        AgentChatMessageRequest(message="안녕하세요", scope="workspace", noteId="0NOTE")


def test_계약이_optional로_둔_필드는_우리도_optional이다() -> None:
    """계약의 `required`는 `[message, scope]`뿐입니다. 우리가 더 엄격하면 적법한 요청이 깨집니다."""
    request = AgentChatMessageRequest(message="안녕하세요", scope="note", noteId="0NOTE")

    assert request.chatKind == "personal"
    assert request.workspaceId is None
    assert request.to_turn("0CHAT").workspace_id == ""
