"""한 턴에 화면에 선 줄이 시각과 함께 순서대로 남나(APP-848 화면 타임라인)."""

from benchmarks.chat.run import _screen
from heymoa.application.dto.turn_events import TextDelta, ThinkingDelta, ToolStarted, TurnEvent


def test_진행_단계_답_첫_글자만_시각과_함께_남긴다() -> None:
    timed: list[tuple[float, TurnEvent]] = [
        (1.0, ThinkingDelta("찾아볼게요")),
        (1.5, ToolStarted(tool_call_id="c1", tool="transcripts.search", summary="스크립트 검색")),
        (3.0, TextDelta(" ")),
        (3.2, TextDelta("답")),
        (3.4, TextDelta("이어서")),
    ]

    assert _screen(timed, started=0.5) == [
        (500, "진행", "찾아볼게요"),
        (1000, "단계", "스크립트 검색"),
        (2700, "답", "답"),
    ]
