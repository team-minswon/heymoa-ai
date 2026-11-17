"""턴 스트림 이벤트 아홉 종의 wire 모양입니다. 계약은 `asyncapi-web-server.yml` 의 `components/messages` 입니다."""

from typing import Annotated, Any, ClassVar, Literal, Self, get_args

from pydantic import Field, StringConstraints

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    ApprovalResolved,
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa.application.identifiers.tsid import CANONICAL_TSID
from heymoa.application.policies.failures import code_of
from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.presentation.schemas.base import Wire

__all__ = [
    "EVENT_WIRES",
    "FAILED",
    "AnyChatEvent",
    "ChatEvent",
    "ErrorEvent",
    "MessageEnd",
    "MessageStart",
    "ThinkingDeltaEvent",
    "Token",
    "ToolApprovalRequest",
    "ToolApprovalResolved",
    "ToolCallResult",
    "ToolCallStart",
    "entry_of",
    "to_wire",
]

FAILED = "요청을 처리하지 못했습니다."
"""실패 사유가 비었을 때 싣는 메시지입니다."""

Tsid = Annotated[str, StringConstraints(pattern=CANONICAL_TSID)]
"""13자 TSID 형식의 id 입니다."""


def name_field(name: str) -> Any:
    """이벤트 이름입니다. 엔트리의 `event` 필드로 나가므로 본문에서는 뺍니다."""
    return Field(default=name, exclude=True)


class Event(Wire):
    """이벤트 하나의 바닥입니다. `source` 로 어느 사건에서 오는지 선언합니다."""

    source: ClassVar[type]

    @classmethod
    def of(cls, event: Any) -> Self:
        """사건의 속성에서 이벤트를 만듭니다."""
        return cls.model_validate(event, from_attributes=True)


class MessageStart(Event):
    """응답 스트림의 시작. 스트림당 정확히 1회이고 항상 첫 이벤트입니다."""

    source: ClassVar[type] = TurnStarted
    event: Literal["message_start"] = name_field("message_start")
    chat_id: str
    message_id: str


class Token(Event):
    """텍스트 조각입니다. 누적 snapshot 이 아니라 델타라 받은 순서대로 이어 붙입니다."""

    source: ClassVar[type] = TextDelta
    event: Literal["token"] = name_field("token")
    delta: str


class ThinkingDeltaEvent(Event):
    """모델이 답을 쓰기 전에 흘린 계획 문장입니다."""

    source: ClassVar[type] = ThinkingDelta
    event: Literal["thinking_delta"] = name_field("thinking_delta")
    text: str


class ToolTargetWire(Wire):
    """카드가 가리키는 곳입니다. 모르는 `kind` 가 오면 web 은 `summary` 를 보여 줍니다."""

    kind: str = Field(description="note · project · query")
    id: str | None = None
    title: str | None = None


class ToolCallStart(Event):
    """도구 호출의 시작입니다. 조회 도구는 승인 없이 여기서 바로 시작합니다."""

    source: ClassVar[type] = ToolStarted
    event: Literal["tool_call_start"] = name_field("tool_call_start")
    tool_call_id: str
    tool: str = Field(description="예: linear.create_issue")
    summary: str | None = Field(default=None, description="UI 표시용 한 줄")
    target: ToolTargetWire | None = Field(
        default=None, description="이 도구가 향하는 곳. 눌러서 그 회의록으로 간다"
    )
    args: dict[str, Any] | None = Field(
        default=None, description="모델이 이 도구를 부른 인자. 승인 카드가 그대로 보여준다"
    )


class ApprovalCardField(Wire):
    """카드 한 줄입니다. `value` 하나이거나, 바뀌는 값이면 `before`·`after` 이고, 명단 교체면 든 · 빠진 · 남은 이름입니다."""

    label: str
    value: str | None = None
    before: str | None = None
    after: str | None = None
    added: list[str] | None = None
    removed: list[str] | None = None
    kept: list[str] | None = None


class ApprovalCardItem(Wire):
    """일괄 쓰기의 대상 하나입니다. 모든 대상에 같은 변경이면 그 줄은 카드 바깥 `fields` 에 둡니다."""

    title: str
    target: str | None = None
    fields: list[ApprovalCardField] = Field(default_factory=list)


class ApprovalCardBody(Wire):
    """메일·이슈 설명처럼 긴 평문입니다. 줄바꿈을 그대로 그립니다."""

    label: str
    text: str


class ApprovalCard(Wire):
    """승인 카드의 구조입니다. 값은 모두 사람이 읽는 이름이고 id 를 싣지 않습니다."""

    title: str
    target: str | None = None
    warning: str | None = None
    fields: list[ApprovalCardField] = Field(default_factory=list)
    items: list[ApprovalCardItem] | None = None
    body: ApprovalCardBody | None = None


class ToolApprovalRequest(Event):
    """쓰기 도구가 실행 전에 멈췄습니다. 이 프레임으로 스트림이 끝납니다."""

    source: ClassVar[type] = ApprovalRequested
    event: Literal["tool_approval_request"] = name_field("tool_approval_request")
    approval_id: Tsid = Field(description="승인 API 호출에 쓰는 13자 TSID")
    tool_call_id: str
    tool: str
    summary: str | None = Field(
        default=None, description="승인 카드의 한 줄 평문. card 가 없을 때 폴백"
    )
    card: ApprovalCard | None = Field(default=None, description="승인 카드의 구조")

    @classmethod
    def of(cls, event: Any) -> Self:
        """사건 안의 승인 요청에서 이벤트를 만듭니다."""
        return super().of(event.request)


class ToolApprovalResolved(Event):
    """승인 결정입니다. `approvalId` 로 승인 요청과 짝을 이루고, 재개 스트림의 첫 프레임입니다."""

    source: ClassVar[type] = ApprovalResolved
    event: Literal["tool_approval_resolved"] = name_field("tool_approval_resolved")
    approval_id: Tsid
    decision: ApprovalDecision


class ToolCallResult(Event):
    """도구 호출의 결과입니다. `toolCallId` 로 시작 이벤트와 짝을 이루고, 실패여도 스트림은 이어집니다."""

    source: ClassVar[type] = ToolFinished
    event: Literal["tool_call_result"] = name_field("tool_call_result")
    tool_call_id: str
    status: ToolStatus
    summary: str | None = None
    url: str | None = Field(default=None, description="생성·수정된 리소스 링크")


class NoteRefWire(Wire):
    """이 턴에 근거로 본 회의록 하나입니다."""

    kind: Literal["note"] = "note"
    id: str
    title: str


class MessageEnd(Event):
    """정상 종료입니다. `content` 는 완성된 응답 전문이고 server 가 히스토리로 저장합니다."""

    source: ClassVar[type] = TurnFinished
    event: Literal["message_end"] = name_field("message_end")
    message_id: str
    content: str
    refs: tuple[NoteRefWire, ...] = ()
    """에이전트가 실제로 본 회의록입니다. 범위 밖 회의록도 여기에 섭니다."""


class ErrorEvent(Event):
    """복구할 수 없는 오류입니다. 이 뒤로 스트림이 끝나고 `message_end` 는 오지 않습니다."""

    source: ClassVar[type] = TurnFailed
    event: Literal["error"] = name_field("error")
    code: str = Field(description="예: LLM_PROVIDER_ERROR, INTERNAL, SERVICE_RESTARTING")
    message: str

    @classmethod
    def of(cls, event: Any) -> Self:
        """실패 종류를 계약의 오류 코드로 옮겨 이벤트를 만듭니다."""
        return cls(code=code_of(event.cause), message=event.message or str(event.cause) or FAILED)


AnyChatEvent = (
    MessageStart
    | Token
    | ThinkingDeltaEvent
    | ToolCallStart
    | ToolApprovalRequest
    | ToolApprovalResolved
    | ToolCallResult
    | MessageEnd
    | ErrorEvent
)
"""계약의 이벤트 전부입니다. 스트림은 이것만 흘립니다."""

ChatEvent = Annotated[AnyChatEvent, Field(discriminator="event")]
"""역직렬화용입니다. `event` 필드로 어느 것인지 가릅니다."""

EVENT_WIRES: tuple[type[AnyChatEvent], ...] = get_args(AnyChatEvent)
"""계약 이벤트 모델의 목록입니다."""

_BY_SOURCE: dict[type, type[AnyChatEvent]] = {wire.source: wire for wire in EVENT_WIRES}


def to_wire(event: Any) -> AnyChatEvent:
    """사건을 짝이 되는 계약 이벤트로 옮깁니다.

    Raises:
        KeyError: 짝이 되는 이벤트가 없을 때입니다.
    """
    return _BY_SOURCE[type(event)].of(event)


def entry_of(event: TurnEvent) -> tuple[str, str]:
    """사건을 스트림 엔트리의 `event` · `data` 로 옮깁니다. 비운 값은 싣지 않습니다."""
    wire = to_wire(event)
    return wire.event, wire.model_dump_json(exclude_none=True)
