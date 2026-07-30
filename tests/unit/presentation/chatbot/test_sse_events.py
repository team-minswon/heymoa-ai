"""SSE 이벤트가 계약대로 나가는가.

OpenAPI가 스트림 이벤트를 표현하지 못해서 계약 준수를 강제할 자리가 이 모델들뿐입니다.
그래서 여기가 유일한 방어선입니다.
"""

import json

import pytest
from pydantic import ValidationError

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
from heymoa.presentation.schemas.events import EVENT_WIRES, FAILED, to_wire
from heymoa.presentation.sse import to_frame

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
