"""SSE 이벤트가 계약대로 나가는가.

OpenAPI가 스트림 이벤트를 표현하지 못해서 계약 준수를 강제할 자리가 이 모델들뿐입니다.
그래서 여기가 유일한 방어선입니다.
"""

import json
from typing import Any, get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from heymoa.application.dto.turn_events import (
    ApprovalRequested,
    ApprovalResolved,
    TextDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from heymoa.domain.exceptions import AnalysisTimeoutError, ContextUnavailableError, DomainError
from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest
from heymoa.presentation.schemas.events import (
    EVENT_WIRES,
    FAILED,
    AnyChatEvent,
    ChatEvent,
    MessageEnd,
    Token,
    ToolCallResult,
    to_wire,
)
from heymoa.presentation.sse import to_frame
from tests.contracts import read_contract

APPROVAL = ApprovalRequest(
    approval_id="0K9GVJT2C4Q7F",
    tool_call_id="call_02",
    tool="linear.create_issue",
    summary="이슈 생성",
)

EVENTS: tuple[TurnEvent, ...] = (
    TurnStarted("0HZX2K7M9Q4AE", "0HZX2K7M9Q4AG"),
    TextDelta("회의에서 정한"),
    ToolStarted("call_01", "linear.search_issues", "Linear 이슈 검색 중"),
    ApprovalRequested(APPROVAL),
    ApprovalResolved("0K9GVJT2C4Q7F", ApprovalDecision.APPROVED),
    ToolFinished("call_02", ToolStatus.SUCCESS, "APP-12 생성됨", "https://linear.app/i/APP-12"),
    TurnFinished("0HZX2K7M9Q4AG", "등록했습니다."),
    TurnFailed(ContextUnavailableError("노트를 못 읽었습니다")),
)
"""계약의 여덟 종을 하나씩 담습니다. 순서는 실제 스트림 순서입니다."""


def test_사건마다_짝이_있다() -> None:
    """짝이 없으면 흘릴 때 `KeyError`입니다. 배포 전에 여기서 잡습니다."""
    assert [type(to_wire(event)) for event in EVENTS] == list(EVENT_WIRES)


def test_이벤트_이름이_계약과_같다() -> None:
    names = [to_wire(event).event for event in EVENTS]

    assert names == [
        "message_start",
        "token",
        "tool_call_start",
        "tool_approval_request",
        "tool_approval_resolved",
        "tool_call_result",
        "message_end",
        "error",
    ]


def test_프레임_형식이_계약과_같다() -> None:
    assert to_frame(to_wire(TextDelta("안녕"))) == 'event: token\ndata: {"delta":"안녕"}\n\n'


def test_message_start에_chat_id가_실린다() -> None:
    """계약이 `chatId`를 필수로 정했습니다. 없으면 server가 스트림을 못 귀속시킵니다."""
    wire = to_wire(TurnStarted("0HZX2K7M9Q4AE", "0HZX2K7M9Q4AG"))

    assert json.loads(wire.model_dump_json())["chatId"] == "0HZX2K7M9Q4AE"


def test_승인_요청을_펴서_담는다() -> None:
    """우리 사건은 요청을 한 겹 안에 들고 있고 계약은 펴진 모양입니다."""
    body = json.loads(to_wire(ApprovalRequested(APPROVAL)).model_dump_json(exclude={"event"}))

    assert body == {
        "approvalId": "0K9GVJT2C4Q7F",
        "toolCallId": "call_02",
        "tool": "linear.create_issue",
        "summary": "이슈 생성",
    }


def test_비운_값은_안_싣는다() -> None:
    """계약이 optional로 둔 것입니다. `null`로 보내면 server가 빈 값을 저장합니다."""
    frame = to_frame(to_wire(ToolStarted("call_01", "linear.search_issues")))

    assert "summary" not in frame


def test_도구_인자는_밖으로_안_나간다() -> None:
    """인자는 사용자가 쓴 원문입니다. 평가만 읽고 계약에는 없습니다."""
    started = ToolStarted("call_01", "transcripts.search", "검색 중", {"query": "리팩터링"})

    body = json.loads(to_wire(started).model_dump_json(exclude={"event"}))

    assert body == {"toolCallId": "call_01", "tool": "transcripts.search", "summary": "검색 중"}


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (ContextUnavailableError("x"), "CONTEXT_UNAVAILABLE"),
        (AnalysisTimeoutError("x"), "TIMEOUT"),
        (DomainError("x"), "INTERNAL"),
    ],
)
def test_실패_종류가_계약의_코드로_나간다(failure: DomainError, code: str) -> None:
    assert to_wire(TurnFailed(failure)).code == code  # type: ignore[union-attr]


def test_사유가_비면_문구를_채운다() -> None:
    """계약이 `message`를 필수로 정했습니다. 빈 문자열은 아무것도 안 알려줍니다."""
    assert to_wire(TurnFailed(DomainError())).message == FAILED  # type: ignore[union-attr]


def test_TSID가_아닌_승인_id는_거절한다() -> None:
    """계약이 못 박은 조용히 깨지는 경로입니다.

    형식이 틀리면 server가 승인 row 등록을 건너뛰어서 카드는 뜨는데 눌러도 404이고,
    스트림은 상한까지 기다리다 거절로 끝납니다. 여기서 막아 시끄럽게 깨뜨립니다.
    """
    bad = ApprovalRequest(approval_id="not-a-tsid", tool_call_id="c1", tool="linear.create_issue")

    with pytest.raises(ValidationError):
        to_wire(ApprovalRequested(bad))


CONTRACT = "contracts/specs/asyncapi-web-server.yml"

CHANNEL = "agentChatStream"
"""채팅 스트림 채널입니다. 계약에는 전사 WebSocket 메시지도 함께 있어서 이 채널로 거릅니다."""


def _contract_messages() -> dict[str, dict[str, Any]]:
    """`agentChatStream`이 나르는 메시지를 `event 이름 → 정의`로 풉니다.

    **목록을 여기 적지 않습니다.** 적으면 계약에 이벤트가 늘어도 이 파일이 모르고 지나갑니다.
    """
    contract = read_contract(CONTRACT)
    components = contract["components"]["messages"]
    keys = [
        str(ref["$ref"]).rsplit("/", 1)[-1]
        for ref in contract["channels"][CHANNEL]["messages"].values()
    ]
    return {components[key]["name"]: components[key] for key in keys}


def _ours() -> dict[str, type[AnyChatEvent]]:
    return {wire.model_fields["event"].default: wire for wire in EVENT_WIRES}


def _payload_names(wire: type[AnyChatEvent]) -> set[str]:
    """계약 표기의 필드 이름입니다. `event`는 프레임의 이름 줄로 나가서 payload에 없습니다."""
    return {info.alias or name for name, info in wire.model_fields.items() if name != "event"}


@pytest.mark.xfail(
    strict=True,
    reason="APP-505: 채팅 계약이 구현보다 앞서 있습니다. 승인 재개가 계약에서는 SSE 이고 우리는 204 라, 경로만 맞추면 겉으로만 맞고 의미가 다릅니다. 계약을 내릴지 구현을 맞출지가 사람 결정입니다.",
)
def test_계약의_채팅_이벤트를_전부_구현했다() -> None:
    """계약에 있는데 우리가 안 내보내면 web이 기다리다 못 받습니다."""
    assert set(_contract_messages()) == set(_ours())


@pytest.mark.xfail(
    strict=True,
    reason="APP-505: 채팅 계약이 구현보다 앞서 있습니다. 승인 재개가 계약에서는 SSE 이고 우리는 204 라, 경로만 맞추면 겉으로만 맞고 의미가 다릅니다. 계약을 내릴지 구현을 맞출지가 사람 결정입니다.",
)
def test_이벤트의_필드가_계약과_같다() -> None:
    """**우리 필드는 snake_case이고 계약은 camelCase입니다.** alias로 대조합니다."""
    ours = _ours()
    mismatched = {
        name: (_payload_names(ours[name]), set(spec["payload"]["properties"]))
        for name, spec in _contract_messages().items()
        if name in ours and _payload_names(ours[name]) != set(spec["payload"]["properties"])
    }

    assert not mismatched


@pytest.mark.xfail(
    strict=True,
    reason="APP-505: 채팅 계약이 구현보다 앞서 있습니다. 승인 재개가 계약에서는 SSE 이고 우리는 204 라, 경로만 맞추면 겉으로만 맞고 의미가 다릅니다. 계약을 내릴지 구현을 맞출지가 사람 결정입니다.",
)
def test_계약이_optional로_둔_필드는_우리도_optional이다() -> None:
    """필수로 좁히면 계약상 유효한 응답을 우리가 만들지 못합니다."""
    ours = _ours()
    mismatched = {}
    for name, spec in _contract_messages().items():
        if name not in ours:
            continue
        contracted = set(spec["payload"]["properties"]) - set(spec["payload"].get("required", []))
        loose = {
            info.alias or field
            for field, info in ours[name].model_fields.items()
            if not info.is_required() and field != "event"
        }
        if loose != contracted:
            mismatched[name] = (loose, contracted)

    assert not mismatched


def test_사건의_종류마다_짝이_하나다() -> None:
    """**이 테스트가 단일화를 지킵니다.**

    사건을 더하고 wire 모델을 안 만들면 `to_wire`가 그 사건을 처음 흘릴 때 터집니다.
    """
    assert set(get_args(TurnEvent.__value__)) == {wire.source for wire in EVENT_WIRES}


def test_계약에_없는_필드는_거부한다() -> None:
    """`extra="forbid"`가 없으면 오타 난 필드가 조용히 사라져서 web이 값을 못 받습니다."""
    with pytest.raises(ValidationError):
        Token(delta="안녕", extra="계약에 없다")  # type: ignore[call-arg]


def test_event_이름으로_역직렬화된다() -> None:
    """server 쪽 계약 테스트와 프레임을 주고받을 때 쓰는 방향입니다."""
    parsed: AnyChatEvent = TypeAdapter(ChatEvent).validate_python(
        {"event": "message_end", "messageId": "0K9GVJT2C4Q2B", "content": "완성된 응답"}
    )

    assert isinstance(parsed, MessageEnd)


def test_도구_상태는_계약의_둘만_받는다() -> None:
    with pytest.raises(ValidationError):
        ToolCallResult(toolCallId="c1", status="pending")  # type: ignore[call-arg]


def test_정상_스트림은_열고_닫는_이벤트가_짝을_이룬다() -> None:
    """`message_start`로 열고 `message_end`로 닫는 것이 계약입니다."""
    frames = "".join(to_frame(to_wire(event)) for event in EVENTS[:-1])

    assert frames.startswith("event: message_start\n")
    assert frames.rstrip().rsplit("event: ", 1)[1].startswith("message_end")


def test_도구_시작과_결과가_같은_id로_짝을_이룬다() -> None:
    """짝이 안 맞으면 web이 진행 중 카드를 영영 못 닫습니다."""
    frames = "".join(
        to_frame(to_wire(event))
        for event in (
            ToolStarted("call_09", "linear.create_issue"),
            ToolFinished("call_09", ToolStatus.SUCCESS),
        )
    )

    assert frames.count('"toolCallId":"call_09"') == 2
