"""턴 스트림 이벤트 아홉 종. server 가 `data` 를 그대로 SSE 로 흘립니다.

OpenAPI가 스트림 이벤트의 스키마를 표현하지 못해서 계약 준수를 강제할 자리가 여기뿐입니다.
직렬화도 테스트 검증도 이 모델들을 거칩니다.

id는 `str`입니다. 실제 값이 13자 TSID(`0K9GVJT2C4Q2A`)라 `UUID`로 두면 첫 요청에서
파싱이 터집니다.

계약: `asyncapi-web-server.yml`의 `components/messages`.
"""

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
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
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
"""사유가 비었을 때 채웁니다. 계약이 `message`를 필수로 정했습니다."""

Tsid = Annotated[str, StringConstraints(pattern=CANONICAL_TSID)]
"""**형식이 틀리면 조용히 깨집니다.** server가 승인 row 등록을 건너뛰어서 카드는 뜨는데
눌러도 404이고, 스트림은 상한까지 기다리다 거절로 끝납니다. 여기서 막으면 시끄럽게
깨져서 우리가 먼저 압니다.
"""


def name_field(name: str) -> Any:
    """이벤트 이름입니다. 엔트리의 `event` 필드로 나가므로 본문에서는 뺍니다."""
    return Field(default=name, exclude=True)


class Event(Wire):
    """이벤트 하나의 바닥입니다.

    `source`로 어느 사건에서 오는지를 자기가 선언합니다. 그래서 새 이벤트를 더할 때
    변환표를 따로 안 고칩니다.
    """

    source: ClassVar[type]

    @classmethod
    def of(cls, event: Any) -> Self:
        """사건의 속성에서 바로 만듭니다. 필드 이름이 같고 계약 표기는 `Wire`가 만듭니다.

        모양이 다른 둘은 이 메서드를 덮어씁니다.
        """
        return cls.model_validate(event, from_attributes=True)


class MessageStart(Event):
    """응답 스트림의 시작. 스트림당 정확히 1회이고 항상 첫 이벤트입니다."""

    source: ClassVar[type] = TurnStarted
    event: Literal["message_start"] = name_field("message_start")
    chat_id: str
    message_id: str


class Token(Event):
    """텍스트 조각. 누적 snapshot이 아니라 델타라 수신 순서대로 이어붙입니다."""

    source: ClassVar[type] = TextDelta
    event: Literal["token"] = name_field("token")
    delta: str


class ThinkingDeltaEvent(Event):
    """모델이 답을 쓰기 전에 흘린 계획 문장입니다. `token`과 갈라야 답변 본문이 깨끗합니다."""

    source: ClassVar[type] = ThinkingDelta
    event: Literal["thinking_delta"] = name_field("thinking_delta")
    text: str


class ToolTargetWire(Wire):
    """카드가 가리키는 곳. **web이 누를 수 있는 칩으로 그립니다.**

    모르는 `kind`가 오면 web은 `summary`로 폴백하므로 도구가 늘어도 화면이 안 깨집니다.
    """

    kind: str = Field(description="note · project · query")
    id: str | None = None
    title: str | None = None


class ToolCallStart(Event):
    """조회 도구는 승인 없이 바로 여기서 시작합니다."""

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
    """**승인 카드가 무엇을 승인하는지 말하려면 이것이 있어야 합니다.**

    없던 시절의 카드는 `{approvalId, tool, summary}` 뿐이라 「어느 프로젝트에 어떤
    설명으로 만드는지」를 못 보여줬습니다 — 사람이 **모르는 채로 눌렀습니다.**

    **`tool_approval_request` 에는 안 싣습니다.** 같은 값이 붙어 있는 두 프레임에 두 번
    나가면 어느 쪽이 정본인지가 흐려집니다. `tool_call_id` 가 둘을 잇습니다.

    AG-UI 는 이 자리를 `TOOL_CALL_ARGS` 로 **델타로** 흘립니다. 우리는 안 쪼갭니다 —
    이 이벤트를 낼 시점에 인자를 이미 통째로 갖고 있어서 쪼갰다 합치는 것이 손해입니다.
    """


class ApprovalCardField(Wire):
    """카드 한 줄입니다. `value` 하나이거나, 바뀌는 값이면 `before`·`after` 둘이고, 명단 교체는 든·빠진·남은 이름입니다."""

    label: str
    value: str | None = None
    before: str | None = None
    after: str | None = None
    added: list[str] | None = None
    removed: list[str] | None = None
    kept: list[str] | None = None


class ApprovalCardItem(Wire):
    """일괄 쓰기의 대상 하나입니다. 모든 대상에 같은 변경이면 그 줄은 카드 바깥 `fields` 에 섭니다."""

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
    """쓰기 도구가 실행 전에 멈췄습니다. **이 프레임으로 스트림이 끝납니다.**

    나머지 절반은 승인 요청이 여는 다음 스트림으로 옵니다. 답을 기다리며 연결을 붙잡고
    있지 않습니다 — 사람이 자리를 뜨면 그 시간이 그대로 우리 쪽 자원 점유가 됩니다.

    `approvalId`는 13자 TSID여야 합니다. 아니면 server가 승인 row 등록을 건너뛰어서
    카드는 뜨지만 눌러도 404입니다.
    """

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
        """요청이 한 겹 안에 들어 있어서 그 안에서 만듭니다."""
        return super().of(event.request)


class ToolApprovalResolved(Event):
    """`approvalId`로 승인 요청과 짝을 이룹니다.

    **재개 스트림의 첫 프레임입니다.** 승인이든 거절이든 오류가 아니고, 그 스트림은
    `message_end`로 끝납니다. 계약이 그렇게 정했습니다.
    """

    source: ClassVar[type] = ApprovalResolved
    event: Literal["tool_approval_resolved"] = name_field("tool_approval_resolved")
    approval_id: Tsid
    decision: ApprovalDecision


class ToolCallResult(Event):
    """`toolCallId`로 시작 이벤트와 짝을 이룹니다.

    실패여도 스트림은 계속됩니다. 도구 토큰 만료(401)가 여기로 옵니다.
    """

    source: ClassVar[type] = ToolFinished
    event: Literal["tool_call_result"] = name_field("tool_call_result")
    tool_call_id: str
    status: ToolStatus
    summary: str | None = None
    url: str | None = Field(default=None, description="생성·수정된 리소스 링크")


class NoteRefWire(Wire):
    """이 턴에 근거로 쓴 회의록 하나입니다. **본 것이지 인용한 것이 아닙니다.**"""

    kind: Literal["note"] = "note"
    id: str
    title: str


class MessageEnd(Event):
    """정상 종료. `content`는 완성된 응답 전문이고 server가 이걸 히스토리로 저장합니다."""

    source: ClassVar[type] = TurnFinished
    event: Literal["message_end"] = name_field("message_end")
    message_id: str
    content: str
    refs: tuple[NoteRefWire, ...] = ()
    """**에이전트가 실제로 본 것**입니다. 모델이 답에 인용했는지는 안 봅니다 — 그건 판정이
    필요하고, 지금 계약이 답하는 것은 "무엇을 봤나"입니다.

    ★ **범위 밖까지 봤다는 알림도 이 줄이 집니다.** 범위가 힌트가 되면서 조회 도구가 밖을 안
    막는데, 넓힌 것을 조용히 넓히면 사용자는 자기가 붙인 것만 봤다고 믿습니다 — 범위 밖
    회의록이 여기 서는 것이 곧 알림이라 새 프레임을 안 만듭니다 (APP-482).

    그래서 예전의 `scopeMiss`(넓힐지 묻는 카드)가 여기서 내려왔습니다. 힌트면 그 턴 안에서
    이미 넘어가 본 뒤라, 넓혀 보고도 없으면 답은 제안이 아니라 「없다」입니다."""


class ErrorEvent(Event):
    """복구 불가 오류. 이 뒤로 스트림이 끝나고 `message_end`는 오지 않습니다.

    도구 실패는 여기가 아니라 `tool_call_result`로 갑니다.
    """

    source: ClassVar[type] = TurnFailed
    event: Literal["error"] = name_field("error")
    code: str = Field(description="예: LLM_PROVIDER_ERROR, INTERNAL, SERVICE_RESTARTING")
    message: str

    @classmethod
    def of(cls, event: Any) -> Self:
        """실패 종류를 계약의 코드로 옮깁니다. 그 표는 `policies/failures.py`가 갖습니다."""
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
"""위 union의 멤버입니다. 아래 표와 테스트가 여기를 순회합니다."""

_BY_SOURCE: dict[type, type[AnyChatEvent]] = {wire.source: wire for wire in EVENT_WIRES}


def to_wire(event: Any) -> AnyChatEvent:
    """짝이 없으면 `KeyError`입니다. 흘리기 전에 테스트가 먼저 잡습니다."""
    return _BY_SOURCE[type(event)].of(event)


def entry_of(event: TurnEvent) -> tuple[str, str]:
    """스트림 엔트리의 `event` · `data` 입니다.

    비운 값은 안 싣습니다. 계약이 optional 로 둔 것을 `null` 로 보내면 server 가 빈 값을
    저장합니다.
    """
    wire = to_wire(event)
    return wire.event, wire.model_dump_json(exclude_none=True)
