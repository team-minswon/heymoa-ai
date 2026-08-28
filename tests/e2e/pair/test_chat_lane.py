"""채팅 lane 이 SSE 로 끝나고 도구가 heymoa-server 를 실제로 치는가.

**도구 경로는 컨테이너에서만 지나갑니다.** 진짜 모델만 낼 수 있는 출력이라, 가짜가
`function_call` 을 낼 줄 알아야 `tool_call_start`·`tool_call_result` 가 열립니다.
"""

from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

NOTE = "0K9GVJT2C4N01"
WORKSPACE = "0K9GVJT2C4W01"


def _events(lines: list[str]) -> list[str]:
    return [line.removeprefix("event: ") for line in lines if line.startswith("event: ")]


def _turn(chat_id: str, scope: str, **extra: object) -> tuple[str, dict[str, object]]:
    body: dict[str, object] = {
        "message": "이 회의에서 정해진 것을 알려 주세요",
        "scope": scope,
        "chatKind": "personal",
        "workspaceId": WORKSPACE,
        "requestedBy": "민수",
        **extra,
    }
    return f"/internal/v1/agent-chats/{chat_id}/messages", body


def test_노트_범위_턴은_message_end로_끝납니다(
    seeded: None, ai_call: Callable[..., tuple[int, list[str]]]
) -> None:
    """**종료 이벤트 없이 닫히면 server 가 응답을 저장하지 않습니다.**"""
    path, body = _turn("0K9GVJT2C4CE1", "note", noteId=NOTE)

    _, lines = ai_call(path, body)

    assert _events(lines)[-1] == "message_end"


def test_노트_범위_턴은_컨텍스트를_서버에서_읽습니다(
    seeded: None, ai_call: Callable[..., tuple[int, list[str]]]
) -> None:
    path, body = _turn("0K9GVJT2C4CE2", "note", noteId=NOTE)

    status, lines = ai_call(path, body)

    assert (status, _events(lines)[0]) == (200, "message_start")


def test_워크스페이스_범위_턴은_도구를_거쳐_갑니다(
    seeded: None, ai_call: Callable[..., tuple[int, list[str]]]
) -> None:
    """`note` 프로파일은 설계상 도구가 없습니다 — `workspace` 로 열립니다."""
    path, body = _turn("0K9GVJT2C4CE3", "workspace")

    _, lines = ai_call(path, body)

    assert _events(lines)[:3] == ["message_start", "tool_call_start", "tool_call_result"]


def test_도구_결과가_서버의_실제_노트를_담습니다(
    seeded: None, ai_call: Callable[..., tuple[int, list[str]]]
) -> None:
    """**우리 픽스처가 아니라 heymoa-server 가 돌려준 것이어야 합니다.**"""
    path, body = _turn("0K9GVJT2C4CE4", "workspace")

    _, lines = ai_call(path, body)

    assert any("짝 회의" in line for line in lines)
