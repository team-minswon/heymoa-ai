"""분석 use case. port가 전부 스텁이라 DB·HTTP·LLM 없이 돈다."""

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment
from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.domain.entities.analysis import (
    ActionItem,
    AnalysisResult,
    Insight,
    Transcript,
)

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items=(ActionItem(content="배포 스크립트 수정", assignee="민수"),),
    insights=(Insight(content="배포가 수동이다"),),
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
        self, result: AnalysisResult | None = None, error: Exception | None = None
    ) -> None:
        self.result = result or RESULT
        self.error = error
        self.calls: list[Transcript] = []

    async def analyze(self, transcript: Transcript) -> AnalysisResult:
        self.calls.append(transcript)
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
        self.failures: list[tuple[str, str, str]] = []

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        self.successes.append((analysis_id, result))

    async def failed(self, callback_url: str, analysis_id: str, code: str, message: str) -> None:
        self.failures.append((analysis_id, code, message))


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
    assert notifier.failures == [("01JABCDEFGHIJ", "LLM_PROVIDER_ERROR", "provider down")]


async def test_전사는_화자와_함께_markdown으로_넘어간다() -> None:
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert "민수: 배포 스크립트 고치자" in analyzer.calls[0].to_markdown()
