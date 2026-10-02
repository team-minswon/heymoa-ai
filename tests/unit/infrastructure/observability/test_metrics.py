"""한 실행이 어디서 얼마나 걸렸나, 그리고 그 값이 trace에 붙나.

**프로덕션에서 점수가 하나도 안 쌓이고 있었습니다.** `_score`가 `score_current_trace`를
썼는데, 이 메서드는 실행이 끝난 뒤 `finally`에서 불려서 그 시점엔 활성 span이 없습니다.
SDK는 매번 "No active span" 경고만 뱉고 조용히 아무것도 안 했습니다. 경고가 stderr로만
나가서 아무도 안 봤습니다. 그래서 값까지 못박습니다.
"""

import asyncio
import logging
import time
from typing import Any, cast

import pytest

from heymoa.infrastructure.observability import (
    ABORTED,
    ANALYSIS,
    ASSEMBLE,
    CHAT,
    CONTEXT_FETCH,
    MODEL,
    OK,
    SEQUENCE_LIMIT,
    TOOL,
    TurnMetrics,
    measure,
)
from heymoa.infrastructure.observability.metrics.names import NONE


class _Client:
    """`create_score` 호출만 받아 적는 가짜입니다."""

    def __init__(self) -> None:
        self.scores: list[dict[str, Any]] = []

    def create_score(self, **kwargs: Any) -> None:
        self.scores.append(kwargs)

    def score_current_trace(self, **kwargs: Any) -> None:
        raise AssertionError(
            "`score_current_trace`를 쓰면 안 됩니다. 실행이 끝난 뒤라 활성 span이 없습니다"
        )


class _Handler:
    def __init__(self, trace_id: str | None) -> None:
        self.last_trace_id = trace_id


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> _Client:
    fake = _Client()
    monkeypatch.setattr("langfuse.get_client", lambda: fake, raising=False)
    return fake


def _metrics() -> TurnMetrics:
    return TurnMetrics(feature=CHAT, run_key="chat-1")


def _finished(trace_id: str | None) -> TurnMetrics:
    metrics = _metrics()
    metrics.mark_output()
    metrics.count_tool("search", {"q": "가"})
    metrics.outcome = OK
    metrics.bind_trace([_Handler(trace_id)])
    metrics.done()
    return metrics


def test_실행의_trace에_점수_다섯이_붙는다(client: _Client) -> None:
    _finished("trace-abc")

    assert {score["name"] for score in client.scores} == {
        "ttft_seconds",
        "total_seconds",
        "busy_seconds",
        "tool_roundtrips",
        "tool_batches",
    }


def test_점수가_그_실행의_trace에_붙는다(client: _Client) -> None:
    _finished("trace-abc")

    assert {score["trace_id"] for score in client.scores} == {"trace-abc"}


def test_도구_왕복_수가_그대로_실린다(client: _Client) -> None:
    _finished("trace-abc")

    assert next(s for s in client.scores if s["name"] == "tool_roundtrips")["value"] == 1.0


def test_trace가_없으면_아무것도_안_남긴다(client: _Client) -> None:
    """키가 없는 로컬·테스트입니다. 여기서 호출하면 경고만 쌓입니다."""
    _finished(None)

    assert client.scores == []


def test_첫_산출물이_없으면_ttft를_빼고_남긴다(client: _Client) -> None:
    """**0으로 남기지 않습니다.** 0은 즉시 응답으로 읽혀서 분포가 거짓말을 합니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "ttft_seconds" not in {score["name"] for score in client.scores}


def test_프리필이_있으면_캐시_적중률도_남긴다(client: _Client) -> None:
    """추세로 봐야 하는 값이라 로그로는 안 보입니다. 프리필 순서가 뒤집혔을 때 여기서 드러납니다."""
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 1000, "input_token_details": {"cache_read": 400}})
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "cache_hit_ratio")["value"] == 0.4


def test_항목이_있으면_항목당_근거_개수를_남긴다(client: _Client) -> None:
    """**근거가 얼마나 붙는지가 이번 개편의 값입니다.** 로그에는 안 나오고 분포로만 봅니다."""
    metrics = _metrics()
    metrics.count_items(2, 3)
    metrics.count_items(2, 1)
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "evidence_per_item")["value"] == 1.0


def test_포화된_섹션_수가_로그와_trace에_남는다(
    client: _Client, caplog: pytest.LogCaptureFixture
) -> None:
    """상한에 닿은 응답을 안 세면 낮은 상한이 내용을 누르는 회귀를 분포로 못 봅니다."""
    metrics = _metrics()
    metrics.count_saturated_section()
    metrics.bind_trace([_Handler("trace-abc")])

    with caplog.at_level(logging.INFO):
        metrics.done()

    assert _fields(caplog)["saturated_sections"] == "1"
    assert next(s for s in client.scores if s["name"] == "saturated_sections")["value"] == 1.0


def test_드롭이_있으면_trace에_점수로_남는다(client: _Client) -> None:
    """근거가 얼마나 죽는지는 분포로만 보입니다. 사유 셋을 합해 한 점수로 남깁니다."""
    metrics = _metrics()
    metrics.count_dropped(2, 1, 0)
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "evidence_dropped")["value"] == 3.0


def test_드롭이_없으면_점수를_안_남긴다(client: _Client) -> None:
    """0을 늘 남기면 분포가 "드롭 없음"으로 눌립니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "evidence_dropped" not in {score["name"] for score in client.scores}


def test_사유별_드롭_수가_로그_한_줄에_실린다(caplog: pytest.LogCaptureFixture) -> None:
    """없는 번호·중복·초과는 고칠 자리가 다릅니다. 합치면 지표를 보고 할 일이 없습니다."""
    with caplog.at_level(logging.INFO), measure(ANALYSIS, "run-1", []) as metrics:
        metrics.count_dropped(2, 1, 3)

    assert _fields(caplog)["dropped_unknown"] == "2"


def test_항목이_없으면_근거_개수를_안_남긴다(client: _Client) -> None:
    """0으로 나누게 되고, 0으로 남기면 "근거를 못 붙였다"로 읽힙니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "evidence_per_item" not in {score["name"] for score in client.scores}


def test_프리필이_없으면_적중률을_안_남긴다(client: _Client) -> None:
    """0으로 나누게 되고, 0%로 남기면 캐시가 안 걸린 것으로 읽힙니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "cache_hit_ratio" not in {score["name"] for score in client.scores}


def test_캐시_쓰기_토큰을_센다() -> None:
    """**최신 모델부터 캐시 쓰기가 안 읽힌 입력보다 비쌉니다.**

    적중률만 보면 프리픽스가 흔들려서 매 호출이 새로 쓰이고 있어도 안 보입니다.
    """
    metrics = _metrics()
    metrics.record_usage(
        {"input_tokens": 1000, "input_token_details": {"cache_read": 100, "cache_creation": 400}}
    )

    assert metrics.cache_write_tokens == 400


def test_프리필이_있으면_캐시_쓰기_비율도_남긴다(client: _Client) -> None:
    metrics = _metrics()
    metrics.record_usage(
        {"input_tokens": 1000, "input_token_details": {"cache_read": 100, "cache_creation": 400}}
    )
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "cache_write_ratio")["value"] == 0.4


def test_게이트웨이_표면의_사용량도_캐시를_0으로_떨어뜨리지_않는다() -> None:
    """**호출이 실제로 돌려주는 모양입니다.** langchain 이 접은 이름만 찾으면 캐시가
    걸린 호출도 지표에서는 0 이 되고, 아무것도 빨개지지 않습니다."""
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400}})

    assert metrics.cache_read_tokens == 400


def test_쓰기를_안_주는_provider도_그냥_센다() -> None:
    """캐시 쓰기를 안 신고하는 provider 가 있습니다. 없으면 0이고 예외가 아닙니다."""
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 1000, "input_token_details": {"cache_read": 400}})

    assert (metrics.cache_read_tokens, metrics.cache_write_tokens) == (400, 0)


def test_프리필이_없으면_쓰기_비율을_안_남긴다(client: _Client) -> None:
    """0으로 나누게 됩니다. 0%로 남기면 캐시를 안 쓴 것으로 읽힙니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "cache_write_ratio" not in {score["name"] for score in client.scores}


def test_langfuse_실패가_실행을_끊지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """관측이 본 기능을 끌고 내려가면 안 됩니다."""

    class _Broken:
        def create_score(self, **kwargs: Any) -> None:
            raise RuntimeError("Langfuse가 죽었습니다")

    monkeypatch.setattr("langfuse.get_client", lambda: _Broken(), raising=False)

    _finished("trace-abc")  # 예외가 새면 여기서 터집니다


def test_콜백이_langfuse가_아니면_trace를_안_잡는다(client: _Client) -> None:
    """콜백 목록에 남의 핸들러가 섞여도 터지지 않아야 합니다."""
    metrics = _metrics()
    metrics.bind_trace([object()])

    assert metrics.trace_id is None


def test_모델_호출이_여러_번이면_단계_시간이_누적된다() -> None:
    """도구 왕복 때문에 실행 하나에 모델 호출이 여러 번입니다."""
    metrics = _metrics()
    with metrics.stage(MODEL):
        pass
    with metrics.stage(MODEL):
        pass

    assert len(metrics.stages) == 1 and metrics.stages[MODEL] > 0


def test_실패한_단계도_시간을_센다() -> None:
    """터진 구간이 안 세지면 느린 원인이 어디인지 로그에서 사라집니다."""
    metrics = _metrics()

    with pytest.raises(RuntimeError), metrics.stage(MODEL):
        raise RuntimeError("모델이 죽었습니다")

    assert MODEL in metrics.stages


def test_첫_산출물은_처음_부른_것만_남는다() -> None:
    metrics = _metrics()
    metrics.mark_output()
    first = metrics.first_output
    metrics.mark_output()

    assert metrics.first_output == first


def test_토큰_정보가_없으면_0으로_센다() -> None:
    """provider마다 안 주는 값이 있습니다. 없다고 터지면 안 됩니다."""
    metrics = _metrics()
    metrics.record_usage(None)

    assert (metrics.prefill_tokens, metrics.cache_read_tokens) == (0, 0)


def test_끝을_못_본_실행은_ok가_아니다(caplog: pytest.LogCaptureFixture) -> None:
    """**끊고 간 실행을 성공으로 세면 성공률이 거짓말을 합니다.** 기본값이 그것을 막습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert f"outcome={ABORTED}" in caplog.records[-1].getMessage()


def test_구간을_나가면_한_줄이_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """마무리를 부르는 쪽이 들고 있으면 새로 재는 자리가 생길 때 빠뜨립니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.outcome = OK

    assert "실행 지표" in caplog.records[-1].getMessage()


def test_예외로_나가도_한_줄이_남는다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        with measure(CHAT, "chat-1", []):
            raise RuntimeError("실행이 죽었습니다")

    assert "실행 지표" in caplog.records[-1].getMessage()


def test_단계_이름이_로그_필드_이름이_된다(caplog: pytest.LogCaptureFixture) -> None:
    """`context_fetch`는 `context_fetch_ms`로 나갑니다. 이름이 곧 대시보드 쿼리입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        with metrics.stage(MODEL):
            pass

    assert f"{MODEL}_ms=" in caplog.records[-1].getMessage()


def _fields(caplog: pytest.LogCaptureFixture) -> dict[str, str]:
    """지표 한 줄을 `이름=값` 사전으로 되돌립니다. 대시보드가 읽는 모양 그대로 봅니다."""
    line = caplog.records[-1].getMessage().removeprefix("실행 지표: ")
    return dict(part.split("=", 1) for part in line.split() if "=" in part)


def _layered(metrics: TurnMetrics) -> None:
    """모델 호출 한 번인 턴입니다. 조회 → 조립 → 첫 토큰 순으로 갑니다."""
    with metrics.stage(CONTEXT_FETCH):
        time.sleep(0.005)
    with metrics.stage(ASSEMBLE):
        time.sleep(0.002)
    metrics.mark_output()


def test_첫_토큰까지의_층을_더하면_ttft가_된다(caplog: pytest.LogCaptureFixture) -> None:
    """**뺄셈으로 구하면 안 잰 시간이 전부 모델 몫으로 넘어갑니다.** 그래서 층이 딱 맞아야 합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _layered(metrics)

    got = _fields(caplog)
    layers = ("entry_ms", "ttft_context_fetch_ms", "ttft_assemble_ms", "ttft_model_ms")

    assert sum(int(got[name]) for name in layers) == int(got["first_token_ms"])


def test_그래프에_들어가기까지가_entry로_따로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """세션 열기와 checkpoint 로드가 여기입니다. 안 재면 모델이 느린 것으로 읽힙니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        time.sleep(0.01)
        _layered(metrics)

    assert int(_fields(caplog)["entry_ms"]) >= 9


def test_첫_토큰_뒤의_조회는_ttft_층을_안_흔든다(caplog: pytest.LogCaptureFixture) -> None:
    """도구 왕복이 `context_fetch`를 더 쌓아도 첫 토큰까지의 값은 그 시점 그대로여야 합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _layered(metrics)
        with metrics.stage(CONTEXT_FETCH):
            time.sleep(0.02)

    got = _fields(caplog)

    assert int(got["context_fetch_ms"]) - int(got["ttft_context_fetch_ms"]) >= 19


def test_첫_토큰이_없으면_층을_아예_안_낸다(caplog: pytest.LogCaptureFixture) -> None:
    """0으로 내면 즉시 답한 턴으로 읽힙니다. 한 글자도 못 낸 턴과 구별이 안 됩니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        with metrics.stage(CONTEXT_FETCH):
            time.sleep(0.005)

    assert not [name for name in _fields(caplog) if name.startswith("ttft_")]


def test_잰_층의_합과_총소요의_차이가_잔차로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """승인 대기와 checkpoint 저장이 여기 앉습니다. 이것을 도구 시간이라고 부르지 않습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _layered(metrics)
        time.sleep(0.02)

    assert int(_fields(caplog)["residual_ms"]) >= 19


def test_도구를_두_번_돌면_시간이_합쳐진다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for _ in range(2):
            with metrics.stage(TOOL):
                time.sleep(0.01)

    assert int(_fields(caplog)["tool_ms"]) >= 19


def test_도구를_안_쓴_턴에는_도구_시간이_안_나온다(caplog: pytest.LogCaptureFixture) -> None:
    """0으로 내면 도구가 순식간에 끝난 턴으로 읽혀서 진짜 도구 턴과 안 갈립니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _layered(metrics)

    assert "tool_ms" not in _fields(caplog)


def test_추론에_태운_토큰을_센다() -> None:
    """effort를 낮췄을 때 무엇이 줄었는지를 이 값이 설명합니다."""
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 10, "output_token_details": {"reasoning": 512}})
    metrics.record_usage({"input_tokens": 10, "output_token_details": {"reasoning": 128}})

    assert metrics.reasoning_tokens == 640


def test_출력_토큰과_추론_토큰을_따로_센다() -> None:
    """서술을 줄여서 무엇이 줄었는지는 출력 토큰이 말합니다. 추론과 겹쳐 세면 안 갈립니다."""
    metrics = _metrics()
    metrics.record_usage({"output_tokens": 120, "output_token_details": {"reasoning": 80}})

    assert (metrics.output_tokens, metrics.reasoning_tokens) == (120, 80)


def test_출력_토큰을_안_주는_provider도_0으로_센다() -> None:
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 10})

    assert metrics.output_tokens == 0


def test_출력_토큰이_호출마다_누적된다() -> None:
    """도구 왕복 때문에 실행 하나에 모델 호출이 여러 번입니다. 마지막 값으로 덮으면 안 됩니다."""
    metrics = _metrics()
    metrics.record_usage({"output_tokens": 30})
    metrics.record_usage({"output_tokens": 12})

    assert metrics.output_tokens == 42


def test_출력_토큰이_로그_한_줄에_실린다(caplog: pytest.LogCaptureFixture) -> None:
    """이 값이 로그에 없으면 서술 감축이 들었는지를 판정할 자리가 없습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert _fields(caplog)["output_tokens"] == "0"


def test_출력_토큰도_trace에_점수로_남는다(client: _Client) -> None:
    metrics = _metrics()
    metrics.record_usage({"output_tokens": 120})
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "output_tokens")["value"] == 120.0


@pytest.mark.parametrize("value", [None, "백이십", [], object(), float("nan")])
def test_출력_토큰이_수가_아니면_0으로_세고_실행을_안_끊는다(value: Any) -> None:
    """계측이 응답을 받은 **뒤에** 붙습니다. 여기서 터지면 이미 만든 답을 통째로 버립니다."""
    metrics = _metrics()
    metrics.record_usage({"output_tokens": value})

    assert metrics.output_tokens == 0


def test_출력_토큰이_0이면_점수를_안_남긴다(client: _Client) -> None:
    """0은 "모델이 아무 토큰도 안 냈다"가 아니라 **usage를 못 받았다**는 뜻입니다.

    분포에 0을 섞으면 중앙값이 내려가서, 서술을 줄인 효과와 구별이 안 됩니다.
    되돌리는 기준이 그 중앙값에 걸려 있습니다 (`docs/issues/APP-355-preamble-trim/spec.md`).
    """
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 10, "output_tokens": 0})
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "output_tokens" not in {score["name"] for score in client.scores}


def test_출력_토큰_점수가_터져도_실행을_안_끊는다(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """점수 하나가 는다고 관측이 본 기능을 끌고 내려갈 자리가 생기면 안 됩니다.

    점수가 없던 시절의 예외 삼킴이 새 점수에도 그대로 걸리는지를 봅니다.
    """

    class _Picky:
        """새 점수 하나만 거부합니다. 앞의 점수에서 터뜨리면 이 테스트가 아무것도 안 봅니다."""

        def create_score(self, **kwargs: Any) -> None:
            if kwargs["name"] == "output_tokens":
                raise RuntimeError("Langfuse가 이 값을 거절했습니다")

    monkeypatch.setattr("langfuse.get_client", lambda: _Picky(), raising=False)
    metrics = _metrics()
    metrics.record_usage({"output_tokens": 120})
    metrics.bind_trace([_Handler("trace-abc")])

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.metrics"):
        metrics.done()  # 예외가 새면 여기서 터집니다

    assert "실행 지표를 trace에 못 남겼습니다" in caplog.records[-1].getMessage()


@pytest.mark.parametrize("details", [None, object(), ["reasoning"], 0])
def test_토큰_상세가_사전이_아닌_어떤_값이어도_0으로_센다(details: Any) -> None:
    """provider마다 이 자리에 무엇을 넣을지가 다릅니다. 사전이 아니면 전부 모르는 값입니다."""
    metrics = _metrics()
    metrics.record_usage({"input_tokens": 10, "output_token_details": details})

    assert metrics.reasoning_tokens == 0


@pytest.mark.parametrize(
    "usage",
    [
        {"input_tokens": None},
        {"input_token_details": {"cache_read": None}},
        {"output_token_details": {"reasoning": None}},
        {"input_tokens": "열"},
    ],
)
def test_토큰_값이_수가_아니면_0으로_세고_실행을_안_끊는다(usage: dict[str, Any]) -> None:
    """계측이 모델 호출 뒤에 붙어 있어서, 여기서 터지면 이미 받은 응답을 통째로 버립니다."""
    metrics = _metrics()
    metrics.record_usage(usage)

    counted = (metrics.prefill_tokens, metrics.cache_read_tokens, metrics.reasoning_tokens)

    assert counted == (0, 0, 0)


def _called(metrics: TurnMetrics, *calls: tuple[str, Any]) -> None:
    for name, args in calls:
        metrics.count_tool(name, args)


def test_무엇을_어떤_순서로_불렀나가_한_줄에_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """개수만으로는 왕복이 왜 늘었는지 못 봅니다. 이름 순서가 그것을 말합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _called(metrics, ("search", {"q": "가"}), ("read", {"id": "1"}), ("read", {"id": "2"}))

    assert _fields(caplog)["tool_seq"] == "search>read>read"


def test_같은_인자로_다시_부른_것을_센다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _called(metrics, ("search", {"q": "가"}), ("search", {"q": "가"}))

    assert _fields(caplog)["tool_repeats"] == "1"


def test_인자가_다르면_반복이_아니다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _called(metrics, ("search", {"q": "가"}), ("search", {"q": "나"}))

    assert _fields(caplog)["tool_repeats"] == "0"


def test_도구가_많으면_이름_목록을_접는다(caplog: pytest.LogCaptureFixture) -> None:
    """로그 한 줄이 폭주하면 그 줄을 읽는 것 자체가 안 됩니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        _called(metrics, *((f"t{n}", {"n": n}) for n in range(15)))

    assert _fields(caplog)["tool_seq"].endswith(">+3")


def test_인자가_없어도_계측이_안_터진다(caplog: pytest.LogCaptureFixture) -> None:
    """계측이 본 기능을 끊으면 안 됩니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.count_tool("search", None)

    assert _fields(caplog)["tool_seq"] == "search"


def test_도구를_안_불러도_두_필드가_나온다(caplog: pytest.LogCaptureFixture) -> None:
    """필드가 사라지면 대시보드 쿼리가 그 턴만 통째로 뺍니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    got = _fields(caplog)

    assert (got.get("tool_seq"), got.get("tool_repeats")) == ("", "0")


def test_승인을_기다린_시간이_따로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """이 값이 총 소요에 섞여 있으면 "왕복을 줄여 몇 초를 얻었나"를 잴 수가 없습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()
        time.sleep(0.02)
        metrics.approval_resolved()

    assert int(_fields(caplog)["approval_wait_ms"]) >= 19


def test_승인이_없던_턴은_대기가_0이다(caplog: pytest.LogCaptureFixture) -> None:
    """`없음`이 아닙니다. 실제로 0초를 기다렸습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert _fields(caplog)["approval_wait_ms"] == "0"


def test_승인을_두_번_받으면_대기가_더해진다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for _ in range(2):
            metrics.approval_requested()
            time.sleep(0.02)
            metrics.approval_resolved()

    assert int(_fields(caplog)["approval_wait_ms"]) >= 39


def test_사용자가_안_돌아오면_닫힐_때까지가_대기다(caplog: pytest.LogCaptureFixture) -> None:
    """승인 요청만 하고 끝난 턴입니다. 기다린 시간을 0으로 적으면 그 턴이 빠릅니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()
        time.sleep(0.02)

    assert int(_fields(caplog)["approval_wait_ms"]) >= 19


def test_기다리는_채로_닫힌_조각은_그렇다고_남긴다() -> None:
    """★ **사람의 대기가 조각 사이로 갔습니다.**

    승인이 스트림을 가르면서(APP-487) 1차는 물어보자마자 닫히고 재개는 물어본 적이
    없습니다 — 조각마다 새로 재면 **5분을 기다려도 둘 다 0** 입니다. 다음 조각이 그
    사이를 이어 재려면 「기다리는 채로 닫혔다」가 남아야 합니다.
    """
    with measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()

    assert metrics.closed_awaiting is True


def test_답을_받고_닫힌_조각은_안_기다리고_있었다() -> None:
    """이어 재면 안 되는 자리입니다. 여기서 참이면 다음 턴의 대기가 부풀려집니다."""
    with measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()
        metrics.approval_resolved()

    assert metrics.closed_awaiting is False


def test_승인이_없던_조각은_안_기다리고_있었다() -> None:
    with measure(CHAT, "chat-1", []) as metrics:
        pass

    assert metrics.closed_awaiting is False


def test_승인_대기는_잔차에서_빠진다(caplog: pytest.LogCaptureFixture) -> None:
    """빼지 않으면 사람을 기다린 시간이 계측 못 한 시간으로 읽힙니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()
        time.sleep(0.02)
        metrics.approval_resolved()

    got = _fields(caplog)

    assert int(got["residual_ms"]) < int(got["approval_wait_ms"])


def test_승인_대기를_뺀_시간이_점수로_남는다(client: _Client) -> None:
    """`total_seconds`는 안 건드립니다. 기존 분포와 비교가 끊깁니다."""
    metrics = _metrics()
    metrics.approval_requested()
    time.sleep(0.02)
    metrics.approval_resolved()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    scores = {score["name"]: score["value"] for score in client.scores}

    assert scores["busy_seconds"] < scores["total_seconds"]


def test_승인만_받고_끝난_턴은_끝을_못_본_것으로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """대기가 길다고 성공으로 세면, 사람이 답을 안 준 턴이 느린 성공 턴으로 보입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.approval_requested()
        time.sleep(0.005)

    assert _fields(caplog)["outcome"] == ABORTED


def test_뺀_만큼이_승인_대기와_같다(client: _Client) -> None:
    """작기만 하면 되는 것이 아닙니다. 다른 값을 빼면 얻은 초를 잘못 셉니다."""
    metrics = _metrics()
    metrics.approval_requested()
    time.sleep(0.02)
    metrics.approval_resolved()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    scores = {score["name"]: score["value"] for score in client.scores}

    assert scores["total_seconds"] - scores["busy_seconds"] == pytest.approx(
        metrics.approval_wait, abs=0.001
    )


def test_거절_갈래로_간_횟수가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """병렬 호출을 켜면 갈래가 섞여 거절이 늘 수 있습니다. 그것을 세는 자리가 여기입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.count_refusal()

    assert _fields(caplog)["refusals"] == "1"


def test_거절이_없으면_0으로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert _fields(caplog)["refusals"] == "0"


async def _busy(metrics: TurnMetrics, name: str, seconds: float) -> None:
    """그 이름의 구간을 열고 `seconds`만큼 다른 일에 양보합니다."""
    with metrics.stage(name):
        await asyncio.sleep(seconds)


async def test_겹친_도구_시간을_두_번_세지_않는다(caplog: pytest.LogCaptureFixture) -> None:
    """병렬 호출 둘이 각자 100ms를 더하면 벽시계 100ms짜리 턴이 200ms로 남습니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        await asyncio.gather(_busy(metrics, TOOL, 0.05), _busy(metrics, TOOL, 0.05))

    assert int(_fields(caplog)["tool_ms"]) < 80


async def test_겹쳐도_잔차가_음수가_안_된다(caplog: pytest.LogCaptureFixture) -> None:
    """잔차는 총소요에서 잰 층을 뺀 몫입니다. 음수는 정의를 어긴 값입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        await asyncio.gather(_busy(metrics, TOOL, 0.05), _busy(metrics, TOOL, 0.05))

    assert int(_fields(caplog)["residual_ms"]) >= 0


async def test_겹치지_않으면_시간이_그대로_합쳐진다(caplog: pytest.LogCaptureFixture) -> None:
    """순차로 돈 두 호출은 지금까지와 같은 값이어야 합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        await _busy(metrics, TOOL, 0.02)
        await _busy(metrics, TOOL, 0.02)

    assert int(_fields(caplog)["tool_ms"]) >= 39


async def test_이름이_다르면_각자의_벽시계를_잰다(caplog: pytest.LogCaptureFixture) -> None:
    """도구와 모델이 서로의 몫을 깎으면 층별 분해가 무너집니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        await asyncio.gather(_busy(metrics, TOOL, 0.03), _busy(metrics, MODEL, 0.03))

    got = _fields(caplog)

    assert (int(got["tool_ms"]) >= 29, int(got["model_ms"]) >= 29) == (True, True)


def test_같은_이름을_중첩하면_바깥_구간만_센다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        with metrics.stage(TOOL):
            with metrics.stage(TOOL):
                time.sleep(0.02)

    assert int(_fields(caplog)["tool_ms"]) < 35


def test_겹친_구간이_예외로_끝나도_시간이_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """터진 호출의 시간이 사라지면 도구 비율이 거짓이 됩니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        with pytest.raises(RuntimeError):
            with metrics.stage(TOOL):
                time.sleep(0.02)
                raise RuntimeError("터졌습니다")

    assert int(_fields(caplog)["tool_ms"]) >= 19


def test_딱_상한만큼_부르면_안_접는다(caplog: pytest.LogCaptureFixture) -> None:
    """상한에서 하나 모자란 자리와 넘은 자리를 같이 다루면 이름 하나가 조용히 사라집니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for index in range(SEQUENCE_LIMIT):
            metrics.count_tool(f"t{index}", {"n": index})

    assert _fields(caplog)["tool_seq"] == ">".join(f"t{index}" for index in range(SEQUENCE_LIMIT))


def test_하나를_더_부르면_그_하나만_접힌다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for index in range(SEQUENCE_LIMIT + 1):
            metrics.count_tool(f"t{index}", {"n": index})

    assert _fields(caplog)["tool_seq"].endswith(">+1")


def test_같은_호출_셋이면_반복이_둘이다(caplog: pytest.LogCaptureFixture) -> None:
    """첫 호출은 반복이 아닙니다. 세 번 부른 턴을 1로 세면 왕복이 얼마나 헛돌았는지가 줄어듭니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for _ in range(3):
            metrics.count_tool("search", {"q": "회의"})

    assert _fields(caplog)["tool_repeats"] == "2"


def test_한_응답이_도구_넷을_불러도_왕복은_하나다(caplog: pytest.LogCaptureFixture) -> None:
    """병렬로 묶은 이득이 왕복 수에 나타나는 자리입니다. 호출 수로 세면 안 줄어 보입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.count_tool_batch()
        for index in range(4):
            metrics.count_tool("read", {"n": index})

    assert _fields(caplog)["tool_batches"] == "1"


def test_호출_수는_왕복과_따로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """근거를 몇 개 읽었나는 왕복이 줄어도 유지돼야 합니다. 둘을 한 값으로 합치면 못 봅니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.count_tool_batch()
        for index in range(4):
            metrics.count_tool("read", {"n": index})

    assert _fields(caplog)["tools"] == "4"


def test_왕복을_두_번_돌면_둘로_쌓인다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for _ in range(2):
            metrics.count_tool_batch()
            metrics.count_tool("read", {})

    assert _fields(caplog)["tool_batches"] == "2"


def test_도구를_안_부른_턴은_왕복이_0이다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert _fields(caplog)["tool_batches"] == "0"


def test_왕복_수가_점수로도_남는다(client: _Client) -> None:
    """`tool_roundtrips`는 호출 수 그대로 둡니다. 정의를 바꾸면 쌓인 분포와 비교가 끊깁니다."""
    metrics = _metrics()
    metrics.count_tool_batch()
    metrics.count_tool("read", {"n": 1})
    metrics.count_tool("read", {"n": 2})
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    scores = {score["name"]: score["value"] for score in client.scores}

    assert (scores["tool_batches"], scores["tool_roundtrips"]) == (1.0, 2.0)


def test_세션을_주면_trace가_대화로_묶인다() -> None:
    """**Langfuse가 이 키로만 trace를 대화로 세웁니다.** 빠지면 한 대화가 낱개로 흩어집니다."""
    with measure(CHAT, "turn-1", [], session="chat-1") as metrics:
        assert metrics.as_metadata()["langfuse_session_id"] == "chat-1"


def test_세션이_없으면_그_키를_아예_안_싣는다() -> None:
    """빈 문자열을 실으면 세션 없는 실행이 전부 한 세션으로 뭉칩니다."""
    with measure(ANALYSIS, "run-1", []) as metrics:
        assert "langfuse_session_id" not in metrics.as_metadata()


def test_호출_id가_순서대로_로그_한_줄에_실린다(caplog: pytest.LogCaptureFixture) -> None:
    """이 줄의 `feature`·`run_key` 와 게이트웨이 기록을 잇는 유일한 열쇠입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage({"input_tokens": 10}, "gen-1")
        metrics.record_usage({"input_tokens": 10}, "gen-2")

    assert _fields(caplog)["provider_request_ids"] == "gen-1,gen-2"


def test_호출_id를_접지_않는다(caplog: pytest.LogCaptureFixture) -> None:
    """도구 이름과 다릅니다. 접는 순간 조인 키가 아니게 됩니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        for index in range(SEQUENCE_LIMIT + 5):
            metrics.record_usage({"input_tokens": 10}, f"gen-{index}")

    assert len(_fields(caplog)["provider_request_ids"].split(",")) == SEQUENCE_LIMIT + 5


def test_호출_id가_없으면_없음으로_남는다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []):
        pass

    assert _fields(caplog)["provider_request_ids"] == NONE


def test_사용량을_못_읽은_호출_수를_로그_한_줄에_낸다(caplog: pytest.LogCaptureFixture) -> None:
    """0 보다 크면 그 실행의 토큰 합계를 믿으면 안 된다는 뜻입니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage({"input_tokens": 10, "input_token_details": {"cache_read": 4}})
        metrics.record_usage({"input_tokens": 10, "input_token_details": {"flex_cache_read": 4}})

    assert _fields(caplog)["unreadable_usage_calls"] == "1"


def test_사용량이_없는_호출도_결손으로_센다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage(None, "gen-1")

    assert _fields(caplog)["unreadable_usage_calls"] == "1"


def test_사용량이_없어도_호출_id는_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """비용은 게이트웨이가 갖고 있습니다. 사용량을 못 받은 호출일수록 열쇠가 필요합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage(None, "gen-1")

    assert _fields(caplog)["provider_request_ids"] == "gen-1"


def test_id를_안_준_호출은_목록을_안_늘린다(caplog: pytest.LogCaptureFixture) -> None:
    """빈 자리를 끼워 넣으면 `,gen-2` 가 되어 조인 키 하나가 빈 문자열로 섭니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage({"input_tokens": 10})
        metrics.record_usage({"input_tokens": 10}, "gen-2")

    assert _fields(caplog)["provider_request_ids"] == "gen-2"


def test_승인으로_조각난_실행은_자기_호출_id만_낸다(caplog: pytest.LogCaptureFixture) -> None:
    """승인이 실행을 가르면 조각마다 줄이 하나씩 납니다. 앞 조각의 id가 따라오면 안 됩니다."""
    with caplog.at_level(logging.INFO):
        with measure(CHAT, "chat-1", []) as before:
            before.record_usage({"input_tokens": 10}, "gen-1")
        with measure(CHAT, "chat-1", []) as after:
            after.record_usage({"input_tokens": 10}, "gen-2")

    assert _fields(caplog)["provider_request_ids"] == "gen-2"


def test_호출_id가_문자열이_아니어도_실행이_안_죽는다(caplog: pytest.LogCaptureFixture) -> None:
    """**부르는 자리가 `finally` 입니다.** 여기서 새면 계측이 채팅과 분석을 통째로 죽입니다."""
    with caplog.at_level(logging.DEBUG), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage({"input_tokens": 10}, cast(str, 7))

    assert "실행 지표를 남기지 못했습니다" in caplog.text


def test_인용_관문_수가_로그_한_줄에_실린다(caplog: pytest.LogCaptureFixture) -> None:
    """표식 없는 줄과 없는 번호를 따로 세야 프롬프트 문제와 번호표 문제가 갈립니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_citations(claims=4, uncited=1, unknown=2)

    assert (_fields(caplog)["claims"], _fields(caplog)["uncited_claims"]) == ("4", "1")


def test_주장_줄이_있으면_표식_없는_비율을_남긴다(client: _Client) -> None:
    metrics = _metrics()
    metrics.record_citations(claims=4, uncited=1, unknown=0)
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert next(s for s in client.scores if s["name"] == "uncited_ratio")["value"] == 0.25


def test_주장_줄이_없으면_비율을_안_남긴다(client: _Client) -> None:
    """0으로 나누게 되고, 0으로 남기면 "전부 인용했다"로 읽힙니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "uncited_ratio" not in {score["name"] for score in client.scores}


def test_고쳐_쓰기_수와_성공_수가_로그_한_줄에_실린다(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.count_repair()

    assert (_fields(caplog)["repairs"], _fields(caplog)["repairs_passed"]) == ("1", "0")


def test_고쳐_쓴_호출의_토큰은_따로도_세고_합계에도_든다(caplog: pytest.LogCaptureFixture) -> None:
    """추가 비용을 갈라 보려면 따로, 턴의 비용을 보려면 합계에 있어야 합니다."""
    with caplog.at_level(logging.INFO), measure(CHAT, "chat-1", []) as metrics:
        metrics.record_usage({"input_tokens": 100, "output_tokens": 10})
        metrics.record_repair_usage({"input_tokens": 120, "output_tokens": 12}, "gen-2")

    fields = _fields(caplog)
    assert (
        fields["repair_prefill_tokens"],
        fields["repair_output_tokens"],
        fields["prefill_tokens"],
        fields["provider_request_ids"],
    ) == ("120", "12", "220", "gen-2")


def test_고쳐_쓴_턴이면_고쳐_쓰기를_trace_점수로_남긴다(client: _Client) -> None:
    metrics = _metrics()
    metrics.count_repair()
    metrics.count_repair_passed()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    scores = {s["name"]: s["value"] for s in client.scores}
    assert (scores["repairs"], scores["repairs_passed"]) == (1.0, 1.0)


def test_고쳐_쓰지_않은_턴은_고쳐_쓰기_점수를_안_남긴다(client: _Client) -> None:
    """0을 늘 남기면 꺼 둔 배포의 턴이 전부 "고쳐 쓸 일 없음" 으로 분포를 누릅니다."""
    metrics = _metrics()
    metrics.bind_trace([_Handler("trace-abc")])
    metrics.done()

    assert "repairs" not in {score["name"] for score in client.scores}
