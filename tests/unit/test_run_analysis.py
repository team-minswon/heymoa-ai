"""분석 use case. port가 전부 스텁이라 DB·HTTP·LLM 없이 돕니다."""

import logging

import pytest

from heymoa_ai.analysis.application.dto import AnalysisJob, JobSegment
from heymoa_ai.analysis.application.run_analysis import RunAnalysis
from heymoa_ai.analysis.domain.entities import AnalysisResult, Transcript
from heymoa_ai.analysis.domain.errors import AnalysisFailedError, AnalysisTimeoutError

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정",
    insights="- 배포가 수동이다",
)


def make_job(analysis_id: str = "01JABCDEFGHIJ") -> AnalysisJob:
    return AnalysisJob(
        analysis_id=analysis_id,
        note_id="01JNOTE000001",
        callback_url=f"http://server/internal/v1/callbacks/analyses/{analysis_id}",
        language="ko",
        participants=("민수",),
        segments=(
            JobSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),
        ),
    )


class StubAnalyzer:
    def __init__(
        self, result: AnalysisResult | None = None, error: BaseException | None = None
    ) -> None:
        self.result = result or RESULT
        self.error = error
        self.calls: list[Transcript] = []
        self.keys: list[tuple[str, str]] = []

    async def analyze(
        self, transcript: Transcript, *, run_key: str, note_id: str = ""
    ) -> AnalysisResult:
        self.calls.append(transcript)
        self.keys.append((run_key, note_id))
        if self.error:
            raise self.error
        return self.result


class StubStore:
    def __init__(self, cached: AnalysisResult | None = None) -> None:
        self.cached = cached
        self.saved: dict[str, AnalysisResult] = {}

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        return self.cached

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        self.saved[analysis_id] = result


class StubNotifier:
    def __init__(self) -> None:
        self.successes: list[tuple[str, AnalysisResult]] = []
        self.failures: list[tuple[str, AnalysisFailedError]] = []

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        self.successes.append((analysis_id, result))

    async def failed(
        self, callback_url: str, analysis_id: str, failure: AnalysisFailedError
    ) -> None:
        self.failures.append((analysis_id, failure))


async def test_분석하고_저장하고_성공을_알린다() -> None:
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert store.saved["01JABCDEFGHIJ"] == RESULT
    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]
    assert notifier.failures == []


async def test_이미_끝난_잡은_다시_분석하지_않고_결과만_재발송한다() -> None:
    analyzer, notifier = StubAnalyzer(), StubNotifier()
    store = StubStore(cached=RESULT)

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert analyzer.calls == []
    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]


async def test_분석이_실패하면_실패를_알리고_저장하지_않는다() -> None:
    analyzer = StubAnalyzer(error=RuntimeError("provider down"))
    store, notifier = StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert store.saved == {}
    assert notifier.successes == []
    assert [(i, str(f)) for i, f in notifier.failures] == [("01JABCDEFGHIJ", "provider down")]


async def test_타임아웃은_타임아웃인_채로_넘어간다() -> None:
    """**use case는 wire 코드를 모릅니다.** 계약 코드로 옮기는 것은 notifier가 하고,
    그 매핑은 `test_notifier.py`가 봅니다. 여기서는 실패의 종류가 안 뭉개지는지만 봅니다.
    """
    analyzer = StubAnalyzer(error=AnalysisTimeoutError("180s"))
    store, notifier = StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert isinstance(notifier.failures[0][1], AnalysisTimeoutError)


async def test_취소는_callback_없이_위로_올라간다() -> None:
    """shutdown입니다. 여기서 실패를 알리면 server가 재요청할 것을 미리 실패로 만드는 셈입니다."""
    import asyncio

    analyzer = StubAnalyzer(error=asyncio.CancelledError())
    store, notifier = StubStore(), StubNotifier()

    with pytest.raises(asyncio.CancelledError):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    assert notifier.failures == []
    assert notifier.successes == []


class BrokenStore(StubStore):
    """DB가 죽은 상황입니다. 읽기·쓰기 어느 쪽이 터질지는 골라서 씁니다."""

    def __init__(self, *, on_get: bool = False, on_save: bool = False) -> None:
        super().__init__()
        self.on_get, self.on_save = on_get, on_save

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        if self.on_get:
            raise ConnectionError("db down")
        return await super().get(analysis_id)

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        if self.on_save:
            raise ConnectionError("db down")
        await super().save(analysis_id, result)


async def test_캐시를_못_읽어도_분석하고_성공을_알린다() -> None:
    """캐시는 재분석을 아끼는 장치입니다. 여기서 터져도 server는 결과를 받아야 합니다."""
    analyzer, notifier = StubAnalyzer(), StubNotifier()

    await RunAnalysis(analyzer, BrokenStore(on_get=True), notifier)(make_job())

    assert len(analyzer.calls) == 1
    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]
    assert notifier.failures == []


async def test_저장에_실패해도_성공을_알린다() -> None:
    """분석은 이미 끝났습니다. 여기서 멈추면 잡이 열린 채로 남습니다."""
    analyzer, notifier = StubAnalyzer(), StubNotifier()

    await RunAnalysis(analyzer, BrokenStore(on_save=True), notifier)(make_job())

    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]
    assert notifier.failures == []


async def test_전사는_화자와_함께_markdown으로_넘어간다() -> None:
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert "민수: 배포 스크립트 고치자" in analyzer.calls[0].to_markdown()


async def test_완료_로그에_소요_시간과_결과_길이가_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """소요가 없으면 큐가 밀리는지 분석이 느린지 구분할 수 없습니다."""
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    with caplog.at_level(logging.INFO):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    done = [r for r in caplog.records if "마쳤습니다" in r.getMessage()]
    assert len(done) == 1
    message = done[0].getMessage()
    assert "01JABCDEFGHIJ" in message
    assert "elapsed=" in message


async def test_분석이_실패하면_스택트레이스와_함께_로그가_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """실패 callback만 나가고 로그가 없으면 LLM이 죽어도 흔적이 안 남습니다."""
    analyzer = StubAnalyzer(error=RuntimeError("provider down"))
    store, notifier = StubStore(), StubNotifier()

    with caplog.at_level(logging.INFO):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    failed = [r for r in caplog.records if "실패했습니다" in r.getMessage()]
    assert len(failed) == 1
    assert "01JABCDEFGHIJ" in failed[0].getMessage()
    assert "elapsed=" in failed[0].getMessage()
    assert failed[0].exc_info is not None


async def test_보관된_결과를_다시_보낼_때도_로그가_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """LLM을 왜 안 돌렸는지가 로그에 없으면 분석이 멈춘 것처럼 보입니다."""
    analyzer, notifier = StubAnalyzer(), StubNotifier()
    store = StubStore(cached=RESULT)

    with caplog.at_level(logging.INFO):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    assert any("보관된 결과" in r.getMessage() for r in caplog.records)


async def test_analyzer에_note_id를_넘긴다() -> None:
    """**이 한 줄이 임베딩 배선의 전부입니다.**

    안 넘기면 `note_id`가 빈 문자열이 되고 임베딩 노드가 조용히 건너뜁니다 — 기능이
    통째로 꺼지는데 다른 어떤 테스트도 안 울립니다. `note_id`에 기본값이 있어서 mypy도
    못 잡습니다. 그래서 여기서 봅니다.

    `run_key`와 다른 값이어야 합니다. `run_key`(=`analysis_id`)는 재분석마다 바뀌어서
    그걸로 지우면 행이 쌓입니다.
    """
    analyzer = StubAnalyzer()

    await RunAnalysis(analyzer, StubStore(), StubNotifier())(make_job("0ANALYSIS0001"))

    assert analyzer.keys == [("0ANALYSIS0001", "01JNOTE000001")]
