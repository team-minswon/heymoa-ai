"""agent 채팅 SSE 이벤트 6종.

**id는 `str`입니다.** 실제 값이 13자 TSID(`0K9GVJT2C4Q2A`)라 `UUID`로 두면 첫 요청에서
파싱이 터집니다. 계약도 `type: string`입니다.


계약: ../docs/contracts/agent-chat.components.asyncapi.yml — 이벤트 정의의 단일 출처입니다.

OpenAPI는 스트림 이벤트의 스키마를 표현하지 못해서 schemathesis가 SSE를 검증하지 못합니다.
그래서 이 모델들이 계약 준수의 유일한 강제 지점입니다. 직렬화도 테스트 검증도 여기를 거칩니다.
"""

from typing import Annotated, Literal

from pydantic import Field

from heymoa_ai.presentation.schemas.base import Wire

__all__ = [
    "AnyChatEvent",
    "ChatEvent",
    "ErrorEvent",
    "MessageEnd",
    "MessageStart",
    "Token",
    "ToolCallResult",
    "ToolCallStart",
]


class MessageStart(Wire):
    """응답 스트림의 시작. 스트림당 정확히 1회."""

    event: Literal["message_start"] = "message_start"
    chatId: str  # noqa: N815 — 계약이 camelCase입니다
    messageId: str  # noqa: N815


class Token(Wire):
    """텍스트 조각. 수신 순서대로 이어붙입니다."""

    event: Literal["token"] = "token"
    delta: str


class ToolCallStart(Wire):
    """외부 도구 호출 시작."""

    event: Literal["tool_call_start"] = "tool_call_start"
    toolCallId: str  # noqa: N815
    tool: str = Field(description="예: linear.create_issue")
    summary: str | None = Field(default=None, description="UI 표시용 한 줄")


class ToolCallResult(Wire):
    """tool_call_start와 toolCallId로 짝을 이룹니다.

    status=error여도 스트림은 계속됩니다. 도구 토큰 만료(401)가 여기로 옵니다.
    """

    event: Literal["tool_call_result"] = "tool_call_result"
    toolCallId: str  # noqa: N815
    status: Literal["success", "error"]
    summary: str | None = None
    url: str | None = Field(default=None, description="생성·수정된 리소스 링크")


class MessageEnd(Wire):
    """정상 종료. content는 완성된 응답 전문이고 server가 이걸 히스토리로 저장합니다(tee)."""

    event: Literal["message_end"] = "message_end"
    messageId: str  # noqa: N815
    content: str


class ErrorEvent(Wire):
    """복구 불가 오류. 이 뒤로 스트림이 끝나고 message_end는 오지 않습니다.

    도구 401은 여기가 아니라 ToolCallResult(status=error)로 갑니다.
    """

    event: Literal["error"] = "error"
    code: str = Field(description="예: LLM_PROVIDER_ERROR, INTERNAL")
    message: str


AnyChatEvent = MessageStart | Token | ToolCallStart | ToolCallResult | MessageEnd | ErrorEvent
"""여섯 이벤트의 합집합. 스트림은 이것만 흘립니다."""

ChatEvent = Annotated[AnyChatEvent, Field(discriminator="event")]
"""역직렬화용입니다. `event` 필드로 어느 타입인지 가릅니다."""


def to_sse(event: AnyChatEvent) -> str:
    """SSE 프레임으로 직렬화합니다. `event:` 이름과 `data:` JSON, 계약이 정한 형식입니다."""
    name = event.event
    data = event.model_dump_json(exclude={"event"}, exclude_none=True)
    return f"event: {name}\ndata: {data}\n\n"
