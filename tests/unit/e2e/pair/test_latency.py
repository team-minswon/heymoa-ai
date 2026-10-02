"""짝 검사의 채팅 턴 지연 측정. 시각은 Valkey 스트림 항목 id 의 밀리초입니다."""

import json
from pathlib import Path

from tests.e2e.pair.latency import measure_turn, record_latency

SENT = 1_000


def _frame(event: str, at: int) -> dict[str, object]:
    return {"event": event, "stream_id": f"{at}-0"}


FRAMES = [
    _frame("message_start", 1_200),
    _frame("thinking_delta", 1_250),
    _frame("tool_call_start", 1_300),
    _frame("token", 1_750),
    _frame("token", 1_800),
    _frame("message_end", 2_400),
]


def test_첫_텍스트_프레임까지의_시간은_턴_시작부터_잰다() -> None:
    """요청을 보낸 시각은 호스트의 `docker compose exec` 기동이 섞여 기준으로 못 씁니다."""
    assert measure_turn(SENT, FRAMES)["first_token_ms"] == 550


def test_첫_진행_줄까지의_시간도_턴_시작부터_잰다() -> None:
    """도구 앞 계획 문장은 답이 아니라 진행 줄로 섭니다. 사용자가 처음 보는 것은 이 줄입니다."""
    assert measure_turn(SENT, FRAMES)["first_thinking_ms"] == 50


def test_끝_프레임까지의_시간은_턴_시작부터_잰다() -> None:
    assert measure_turn(SENT, FRAMES)["end_ms"] == 1_200


def test_턴_시작까지의_대기를_따로_적는다() -> None:
    assert measure_turn(SENT, FRAMES)["start_ms"] == 200


def test_텍스트가_없는_턴은_첫_텍스트를_비운다() -> None:
    """승인 대기로 끝난 턴은 텍스트 없이 끝납니다. 0 으로 적으면 가장 빠른 턴처럼 보입니다."""
    frames = [_frame("message_start", 1_100), _frame("tool_approval_request", 1_500)]

    assert measure_turn(SENT, frames)["first_token_ms"] is None


def test_기록은_한_턴에_한_줄로_덧붙인다(tmp_path: Path) -> None:
    path = tmp_path / "latency.jsonl"
    record_latency(path, "턴_a", measure_turn(SENT, FRAMES))
    record_latency(path, "턴_b", measure_turn(SENT, FRAMES))

    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert [line["test"] for line in lines] == ["턴_a", "턴_b"]
