"""heymoa provider 의 쓰기가 승인 카드에서 멈추고, 결정 뒤 heymoa-server 내부 쓰기 경로까지 가는가(APP-929).

ai 로 직접 턴을 보내므로 server 에는 이 카드의 승인 행이 없습니다. 그래서 승인하면 server 가
`AGENT_APPROVAL_INVALID` 로 거절하는 것까지가 이 파일이 보는 왕복입니다 — 요청이 server 의 쓰기 가드에
닿았다는 뜻입니다. server 가 채팅을 몰아 승인 행을 만드는 전체 왕복은 server 쪽 짝 검사가 봅니다.
"""

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

WORKSPACE = "0K9GVJT2C4W01"
PROJECT = "0K9GVJT2C4P01"
MEMBER = "0K9GVJT2C4B01"
CONTENT = "짝 점검 할 일"

Call = Callable[..., tuple[int, list[str]]]
Frames = Callable[[str], list[dict[str, Any]]]


@pytest.fixture
def heymoa_write(fake_model: Callable[..., dict[str, Any]]) -> Iterator[None]:
    """가짜 모델이 heymoa provider 에 넘기고, provider 안에서 할 일 만들기를 부르게 합니다."""
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_PLAN": json.dumps(
                [
                    {
                        "name": "handoff_heymoa",
                        "args": {
                            "intent": "tasks",
                            "target": "짝 프로젝트",
                            "task": f"할 일 '{CONTENT}' 를 만듭니다",
                            "expected": "만든 할 일",
                            "background": "",
                        },
                    },
                    {
                        "name": "heymoa_create_task",
                        "args": {"project_id": PROJECT, "content": CONTENT},
                    },
                ]
            ),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def _body(turn_id: str, **extra: object) -> dict[str, object]:
    return {
        "message": f"짝 프로젝트에 '{CONTENT}' 할 일을 만들어 주세요",
        "workspaceId": WORKSPACE,
        "requestedBy": "민수",
        "requestedByUserId": MEMBER,
        "turnId": turn_id,
        **extra,
    }


def _card(ai_call: Call, turn_frames: Frames) -> tuple[str, str, dict[str, Any]]:
    chat_id, turn_id = new_tsid().to_string(), new_tsid().to_string()
    ai_call(f"/internal/v1/agent-chats/{chat_id}/messages", _body(turn_id))
    return chat_id, turn_id, turn_frames(turn_id)[-1]


def _after(turn_frames: Frames, turn_id: str, seen: int) -> list[dict[str, Any]]:
    """결정 뒤 같은 스트림에 이어 쓴 프레임입니다. 앞 조각의 승인 카드가 마지막인 동안은 기다립니다."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        frames = turn_frames(turn_id)
        if len(frames) > seen and frames[-1]["event"] in {"message_end", "error"}:
            return frames[seen:]
        time.sleep(1)
    raise AssertionError("결정 뒤 종료 프레임이 안 왔습니다")


def test_heymoa_쓰기는_server_도구_이름의_승인_카드에서_멈춘다(
    seeded: None, heymoa_write: None, ai_call: Call, turn_frames: Frames
) -> None:
    _, _, last = _card(ai_call, turn_frames)

    assert (last["event"], last["tool"], CONTENT in (last.get("summary") or "")) == (
        "tool_approval_request",
        "heymoa_create_task",
        True,
    )


@pytest.mark.parametrize(
    ("decision", "status", "summary"),
    [
        ("REJECTED", "success", "승인하지 않아 실행하지 않았어요"),
        # ai 로 직접 낸 카드라 server 에 승인 행이 없어 쓰기 가드가 거절합니다. 요청이 server 에 닿은 증거입니다.
        ("APPROVED", "error", None),
    ],
)
def test_결정_뒤_결과가_이어지고_턴이_끝난다(
    seeded: None,
    heymoa_write: None,
    ai_call: Call,
    turn_frames: Frames,
    decision: str,
    status: str,
    summary: str | None,
) -> None:
    """거절이면 server 에 쓰지 않고 사용자용 문장이, 승인이면 server 쓰기 가드의 거절이 결과로 섭니다."""
    chat_id, turn_id, card = _card(ai_call, turn_frames)
    seen = len(turn_frames(turn_id))

    accepted, _ = ai_call(
        f"/internal/v1/agent-chats/{chat_id}/approvals/{card['approvalId']}/resolve",
        _body(turn_id, decision=decision),
    )
    frames = _after(turn_frames, turn_id, seen)
    result = next(frame for frame in frames if frame["event"] == "tool_call_result")

    shown = result.get("summary") if summary is None else summary
    assert (accepted, result["status"], result.get("summary"), frames[-1]["event"]) == (
        202,
        status,
        shown,
        "message_end",
    )


def test_영어_세션의_승인_재개는_영어_카드와_거절_안내를_유지합니다(
    seeded: None, heymoa_write: None, ai_call: Call, turn_frames: Frames
) -> None:
    chat_id, turn_id = new_tsid().to_string(), new_tsid().to_string()
    status, _ = ai_call(
        f"/internal/v1/agent-chats/{chat_id}/messages", _body(turn_id, language="en")
    )
    card = turn_frames(turn_id)[-1]
    assert (status, card["event"], card["card"]["title"]) == (
        202,
        "tool_approval_request",
        "Create task",
    )
    seen = len(turn_frames(turn_id))
    accepted, _ = ai_call(
        f"/internal/v1/agent-chats/{chat_id}/approvals/{card['approvalId']}/resolve",
        _body(turn_id, language="en", decision="REJECTED"),
    )
    frames = _after(turn_frames, turn_id, seen)
    result = next(frame for frame in frames if frame["event"] == "tool_call_result")
    assert (accepted, result["summary"], frames[-1]["event"]) == (
        202,
        "Not run because approval was declined.",
        "message_end",
    )
