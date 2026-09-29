"""채팅 lane 이 `202` 로 끊고 프레임을 턴 스트림에 끝까지 쓰는가, 도구가 heymoa-server 를 실제로 치는가.

응답은 SSE 가 아닙니다(APP-550). 프레임은 Valkey 스트림 `heymoa:turn:{turnId}` 에 서고 server 가
그것을 읽어 흘립니다(APP-541). 그래서 여기서도 스트림을 읽습니다 — `turn_frames`.

**도구 경로는 컨테이너에서만 지나갑니다.** 진짜 모델만 낼 수 있는 출력이라, 가짜가
`function_call` 을 낼 줄 알아야 `tool_call_start`·`tool_call_result` 가 열립니다.
"""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from heymoa.application.identifiers.tsid import new_tsid

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"
WORKSPACE = "0K9GVJT2C4W01"

Call = Callable[..., tuple[int, list[str]]]
Frames = Callable[[str], list[dict[str, Any]]]


def _events(frames: list[dict[str, Any]]) -> list[str]:
    return [frame["event"] for frame in frames]


def _turn(ai_call: Call, turn_frames: Frames, **extra: object) -> tuple[int, list[dict[str, Any]]]:
    """새 채팅에 턴 하나를 보내고 그 스트림을 종료까지 읽습니다.

    **범위를 턴마다 받습니다**(APP-482). `noteIds` 가 비면 워크스페이스 범위입니다.
    chat id 와 turn id 는 호출마다 새로 만듭니다. turn id 가 겹치면 지난 실행의 스트림을
    읽어 지금 실행의 실패를 못 보고(`PAIR_KEEP=1` 재실행), chat id 가 겹치면 앞 턴의 도구
    출력이 이력에 남아 가짜 모델이 두 번째 턴으로 보고 도구를 안 부릅니다.
    """
    chat_id, turn_id = new_tsid().to_string(), new_tsid().to_string()
    body: dict[str, object] = {
        "message": "이 회의에서 정해진 것을 알려 주세요",
        "workspaceId": WORKSPACE,
        "requestedBy": "민수",
        "turnId": turn_id,
        **extra,
    }
    status, _ = ai_call(f"/internal/v1/agent-chats/{chat_id}/messages", body)
    return status, turn_frames(turn_id)


def test_턴은_202로_끊고_message_end로_끝납니다(
    seeded: None, ai_call: Call, turn_frames: Frames
) -> None:
    """**종료 프레임 없이 멈추면 server 의 워치독이 5분 뒤에야 실패로 굳힙니다.**"""
    status, frames = _turn(ai_call, turn_frames, noteIds=[NOTE])

    assert (status, _events(frames)[-1]) == (202, "message_end")


def test_노트를_집은_턴은_컨텍스트를_서버에서_읽습니다(
    seeded: None, ai_call: Call, turn_frames: Frames
) -> None:
    _, frames = _turn(ai_call, turn_frames, noteIds=[NOTE])

    assert _events(frames)[0] == "message_start"


def test_노트를_안_집은_턴은_도구를_거쳐_갑니다(
    seeded: None, ai_call: Call, turn_frames: Frames
) -> None:
    """노트를 안 집으면 워크스페이스 범위라 검색 도구가 붙습니다."""
    _, frames = _turn(ai_call, turn_frames)

    assert _events(frames)[:3] == ["message_start", "tool_call_start", "tool_call_result"]


@pytest.fixture
def read_tool(fake_model: Callable[..., dict[str, Any]]) -> Iterator[None]:
    """가짜 모델이 목록의 N1 을 읽게 합니다. 스키마로 채운 자리표시 값은 번호표에 없어 도구가 서버까지 안 갑니다."""
    fake_model(
        "/configure",
        {
            "TOOLCALL": "1",
            "TOOLCALL_NAME": "notes_read",
            "TOOLCALL_ARGS": json.dumps({"note": "N1"}),
        },
    )
    try:
        yield None
    finally:
        fake_model("/configure", {})


def test_도구_결과가_서버의_실제_노트를_담습니다(
    seeded: None, read_tool: None, ai_call: Call, turn_frames: Frames
) -> None:
    """**우리 픽스처가 아니라 heymoa-server 가 돌려준 것이어야 합니다.**"""
    _, frames = _turn(ai_call, turn_frames)

    assert any("짝 회의" in json.dumps(frame, ensure_ascii=False) for frame in frames)
