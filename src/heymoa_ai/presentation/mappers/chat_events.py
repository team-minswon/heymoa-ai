"""도메인 이벤트 → 계약 wire 이벤트.

한 줄짜리 매핑을 파일로 두는 이유는 레이어 계약입니다 — infrastructure가 presentation을
import할 수 없어서 변환이 이쪽에 있어야 합니다. **새 이벤트를 더할 때 고칠 곳은 여기 한 곳입니다.**
"""

from heymoa_ai.domain.entities.chat import (
    ApprovalRequested,
    ApprovalResolved,
    ChatTurnEvent,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa_ai.presentation.schemas.chat_events import (
    AnyChatEvent,
    ErrorEvent,
    MessageEnd,
    MessageStart,
    Token,
    ToolApprovalRequest,
    ToolApprovalResolved,
    ToolCallResult,
    ToolCallStart,
)

__all__ = ["to_wire"]


def to_wire(event: ChatTurnEvent) -> AnyChatEvent:
    match event:
        case TurnStarted(chat_id=chat_id, message_id=message_id):
            return MessageStart(chatId=chat_id, messageId=message_id)
        case TextDelta(delta=delta):
            return Token(delta=delta)
        case ToolStarted(tool_call_id=call_id, tool=tool, summary=summary):
            return ToolCallStart(toolCallId=call_id, tool=tool, summary=summary)
        case ApprovalRequested(
            approval_id=approval_id, tool_call_id=call_id, tool=tool, summary=summary
        ):
            return ToolApprovalRequest(
                approvalId=approval_id, toolCallId=call_id, tool=tool, summary=summary
            )
        case ApprovalResolved(approval_id=approval_id, decision=decision):
            return ToolApprovalResolved(approvalId=approval_id, decision=decision)
        case ToolFinished(tool_call_id=call_id, status=status, summary=summary, url=url):
            return ToolCallResult(toolCallId=call_id, status=status, summary=summary, url=url)
        case TurnFinished(message_id=message_id, content=content):
            return MessageEnd(messageId=message_id, content=content)
        case TurnFailed(code=code, message=message):
            return ErrorEvent(code=code, message=message)
