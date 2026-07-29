"""턴 지표가 Langfuse trace에 실제로 붙는지 봅니다 (APP-251).

**프로덕션에서 점수가 하나도 안 쌓이고 있었습니다.** `_score`가 `score_current_trace`를
썼는데, 이 메서드는 턴이 끝난 뒤 `finally`에서 불려서 그 시점엔 활성 span이 없습니다.
SDK는 매 턴 "No active span" 경고만 뱉고 조용히 아무것도 안 했습니다. 24시간에 16번,
채팅 턴 수와 정확히 같았습니다.

경고가 stderr로만 나가서 아무도 안 봤습니다. 그래서 값까지 못박습니다.
"""

from typing import Any

import pytest

from heymoa_ai.platform.observability.metrics import TurnMetrics


class _Client:
    """`create_score` 호출만 받아 적는 가짜입니다."""

    def __init__(self) -> None:
        self.scores: list[dict[str, Any]] = []

    def create_score(self, **kwargs: Any) -> None:
        self.scores.append(kwargs)

    def score_current_trace(self, **kwargs: Any) -> None:
        raise AssertionError(
            "`score_current_trace`를 쓰면 안 됩니다. 턴이 끝난 뒤라 활성 span이 없습니다"
        )


class _Handler:
    def __init__(self, trace_id: str | None) -> None:
        self.last_trace_id = trace_id


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> _Client:
    fake = _Client()
    monkeypatch.setattr("langfuse.get_client", lambda: fake, raising=False)
    return fake


def _finished(trace_id: str | None) -> TurnMetrics:
    metrics = TurnMetrics(feature="chat", run_key="chat-1")
    metrics.mark_output()
    metrics.count_tool()
    metrics.bind_trace([_Handler(trace_id)])
    metrics.done("ok")
    return metrics


def test_턴의_trace에_점수_셋이_붙는다(client: _Client) -> None:
    _finished("trace-abc")

    names = {score["name"] for score in client.scores}
    assert names == {"ttft_seconds", "total_seconds", "tool_roundtrips"}
    assert {score["trace_id"] for score in client.scores} == {"trace-abc"}


def test_도구_왕복_수가_그대로_실린다(client: _Client) -> None:
    _finished("trace-abc")

    tool_score = next(s for s in client.scores if s["name"] == "tool_roundtrips")
    assert tool_score["value"] == 1.0


def test_trace가_없으면_아무것도_안_남긴다(client: _Client) -> None:
    """키가 없는 로컬·테스트입니다. 여기서 호출하면 경고만 쌓입니다."""
    _finished(None)

    assert client.scores == []


def test_첫_산출물이_없으면_ttft를_빼고_남긴다(client: _Client) -> None:
    """**0으로 남기지 않습니다.** 0은 즉시 응답으로 읽혀서 분포가 거짓말을 합니다."""
    metrics = TurnMetrics(feature="chat", run_key="chat-1")
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done("aborted")

    names = {score["name"] for score in client.scores}
    assert "ttft_seconds" not in names
    assert names == {"total_seconds", "tool_roundtrips"}


def test_langfuse_실패가_턴을_끊지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """관측이 본 기능을 끌고 내려가면 안 됩니다."""

    class _Broken:
        def create_score(self, **kwargs: Any) -> None:
            raise RuntimeError("Langfuse가 죽었습니다")

    monkeypatch.setattr("langfuse.get_client", lambda: _Broken(), raising=False)

    _finished("trace-abc")  # 예외가 새면 여기서 터집니다


def test_콜백이_langfuse가_아니면_trace를_안_잡는다(client: _Client) -> None:
    """콜백 목록에 남의 핸들러가 섞여도 터지지 않아야 합니다."""
    metrics = TurnMetrics(feature="chat", run_key="chat-1")
    metrics.bind_trace([object()])

    assert metrics.trace_id is None
