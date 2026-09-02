"""분석 한 건이 오면 무슨 순서로 무슨 일이 벌어지나.

협력자가 전부 스텁이라 DB도 HTTP도 LLM도 없이 돕니다.

가장 많이 보는 것은 순서입니다. `behaviors.md`가 "저장 실패해도 callback이 먼저"라고
정했고, 설계는 "요약이 본체이고 색인은 곁가지"라고 정했습니다. 실패를 삼키는 것으로는
부족합니다 — **멈추는 것과 실패하는 것은 다릅니다.** 보관이나 색인이 멈추면 요약이
끝났는데도 맡긴 쪽의 Job이 계속 기다립니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest

from heymoa.application.dto.analysis_job import AnalysisJob
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.notifier import AnalysisNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.ledger import CandidateLedger
from heymoa.domain.entities.transcript import Transcript
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from tests.doubles.ports import Archive, Blocking, Measure, Running, Search
from tests.factories.transcripts import RESULT, transcript


class _Notifier(AnalysisNotifier):
    def __init__(self, breaks: bool = False) -> None:
        self.told: list[str] = []
        self.failures: list[AnalysisFailedError] = []
        self.breaks = breaks

    async def notify_succeeded(
        self, callback: CallbackTarget, analysis_id: str, result: AnalysisResult
    ) -> None:
        self.told.append("succeeded")
        if self.breaks:
            raise RuntimeError("heymoa-server가 500을 줬습니다")

    async def notify_failed(
        self, callback: CallbackTarget, analysis_id: str, error: AnalysisFailedError
    ) -> None:
        self.told.append("failed")
        self.failures.append(error)


class _Analyzer(TranscriptAnalyzer):
    def __init__(self, fails: bool = False, *, error: BaseException | None = None) -> None:
        self.fails = fails
        self.error = error
        self.run_keys: list[str] = []
        self.ledgers: list[CandidateLedger | None] = []
        """analyzer가 실제로 받은 원장입니다. 뒤 요청의 원장이 섞이면 여기서 드러납니다."""

    async def analyze(
        self, transcript: Transcript, *, ledger: CandidateLedger | None = None, run_key: str
    ) -> AnalysisResult:
        self.run_keys.append(run_key)
        self.ledgers.append(ledger)
        if self.error is not None:
            raise self.error
        if self.fails:
            raise AnalysisFailedError("요약이 죽었습니다")
        return RESULT


MAX_CHUNK_SIZE = 500
INDEXING_TIMEOUT_SECONDS = 60.0

FAKE_TOKEN = "not-a-secret"  # noqa: S105 — 테스트용 자리표시자입니다


def _job(ledger: CandidateLedger | None = None) -> AnalysisJob:
    return AnalysisJob(
        analysis_id="a-1",
        note_id="n-1",
        callback=CallbackTarget(url="https://server.internal/cb", token=FAKE_TOKEN),
        transcript=transcript(),
        ledger=ledger,
    )


def _service(
    *,
    analyzer: _Analyzer | None = None,
    archive: Archive | None = None,
    search: Search | None = None,
    notifier: _Notifier | None = None,
    running: SingleFlight | None = None,
) -> TranscriptAnalysisService:
    indexing = TranscriptIndexingService(
        search or Search(),  # type: ignore[arg-type]
        Measure(),  # type: ignore[arg-type]
        MAX_CHUNK_SIZE,
    )
    return TranscriptAnalysisService(
        analyzer or _Analyzer(),
        archive or Archive(),
        notifier or _Notifier(),
        indexing,
        running or Running(),
        INDEXING_TIMEOUT_SECONDS,
    )


async def test_보관이_멈춰도_callback이_나간다() -> None:
    slow = Blocking()
    notifier = _Notifier()
    service = _service(archive=Archive(slow), notifier=notifier)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    assert notifier.told == ["succeeded"]
    slow.release.set()
    await running


async def test_색인이_멈춰도_callback이_나간다() -> None:
    slow = Blocking()
    notifier = _Notifier()
    service = _service(search=Search(slow), notifier=notifier)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    assert notifier.told == ["succeeded"]
    slow.release.set()
    await running


async def test_알린_뒤에_보관한다() -> None:
    archive = Archive()
    service = _service(archive=archive)
    await service(_job())
    assert archive.saved == ["a-1"]


async def test_색인도_끝까지_회수한다() -> None:
    """알린 뒤이지만 버리지는 않습니다. 안 회수하면 색인이 혼자 남습니다."""
    search = Search()
    await _service(search=search)(_job())
    assert search.indexed


async def test_요약이_죽으면_색인을_접는다() -> None:
    """안 접으면 실패 통지가 색인만큼 늦습니다."""
    search = Search(Blocking())
    await _service(analyzer=_Analyzer(fails=True), search=search)(_job())
    assert not search.indexed


async def test_요약이_죽으면_실패를_알린다() -> None:
    notifier = _Notifier()
    await _service(analyzer=_Analyzer(fails=True), notifier=notifier)(_job())
    assert notifier.told == ["failed"]


async def test_알리기가_실패해도_보관은_한다() -> None:
    """보관분이 워치독 재요청의 복구 경로입니다. 없으면 분석을 처음부터 다시 돕니다."""
    archive = Archive()
    await _service(archive=archive, notifier=_Notifier(breaks=True))(_job())
    assert archive.saved == ["a-1"]


async def test_알리기가_실패해도_색인을_회수한다() -> None:
    search = Search()
    await _service(search=search, notifier=_Notifier(breaks=True))(_job())
    assert search.indexed


async def test_요청이_취소되면_색인도_접힌다() -> None:
    """안 접으면 끝난 요청의 색인이 혼자 남아 최대 1분 동안 DB를 갱신합니다."""
    slow = Blocking()
    search = Search(slow)
    service = _service(analyzer=_Hanging(), search=search)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert not search.indexed


class _Hanging(_Analyzer):
    """요약이 안 끝나는 사이에 요청이 취소되는 상황입니다."""

    async def analyze(
        self, transcript: Transcript, *, ledger: CandidateLedger | None = None, run_key: str
    ) -> AnalysisResult:
        await asyncio.Event().wait()
        raise AssertionError("여기 오지 않습니다")


async def test_취소는_callback_없이_위로_올라간다() -> None:
    """종료 신호입니다. 여기서 실패를 알리면 server가 재요청할 것을 미리 실패로 만드는 셈입니다."""
    notifier = _Notifier()
    running = asyncio.create_task(_service(analyzer=_Hanging(), notifier=notifier)(_job()))
    await asyncio.sleep(0)
    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running

    assert notifier.told == []


async def test_이미_돌고_있으면_아무것도_안_한다() -> None:
    """워치독 재요청과 원래 실행이 겹치면 callback이 두 번 나갑니다."""
    notifier = _Notifier()

    await _service(notifier=notifier, running=Running(taken=True))(_job())

    assert notifier.told == []


async def test_보관된_결과가_있으면_다시_분석하지_않는다() -> None:
    """재요청의 복구 경로입니다. 여기서 다시 돌면 이미 낸 돈을 또 씁니다."""
    analyzer = _Analyzer()

    await _service(analyzer=analyzer, archive=Archive(kept=RESULT))(_job())

    assert analyzer.run_keys == []


async def test_보관된_결과를_그대로_다시_보낸다() -> None:
    notifier = _Notifier()

    await _service(archive=Archive(kept=RESULT), notifier=notifier)(_job())

    assert notifier.told == ["succeeded"]


async def test_보관분을_못_읽으면_새로_분석한다() -> None:
    """보관은 재분석을 아끼는 장치입니다. 여기서 터져도 server는 결과를 받아야 합니다."""
    analyzer = _Analyzer()

    await _service(analyzer=analyzer, archive=Archive(breaks_on_get=True))(_job())

    assert analyzer.run_keys == ["a-1"]


async def test_실패의_종류가_안_뭉개진다() -> None:
    """**계약 코드로 옮기는 것은 notifier가 합니다.** 여기서 뭉개면 그쪽이 구분할 근거를 잃습니다."""
    notifier = _Notifier()
    timeout = AnalysisTimeoutError("300초를 넘겼습니다")

    await _service(analyzer=_Analyzer(error=timeout), notifier=notifier)(_job())

    assert notifier.failures == [timeout]


async def test_색인은_잡의_note_id로_한다() -> None:
    """**이 한 줄이 검색 배선의 전부입니다.**

    `analysis_id`로 색인하면 재분석마다 키가 바뀌어서 옛 조각이 안 지워지고 쌓입니다.
    """
    search = Search()

    await _service(search=search)(_job())

    assert search.note_ids == ["n-1"]


async def test_색인이_실패해도_요약은_나간다() -> None:
    """그 노트가 검색에서 빠질 뿐입니다. 요약을 막을 이유가 아닙니다."""
    notifier = _Notifier()

    await _service(search=Search(breaks=True), notifier=notifier)(_job())

    assert notifier.told == ["succeeded"]


async def test_완료_로그에_소요_시간이_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """소요가 없으면 접수가 밀리는지 분석이 느린지 구분할 수 없습니다."""
    with caplog.at_level(logging.INFO):
        await _service()(_job())

    done = [r.getMessage() for r in caplog.records if "마쳤습니다" in r.getMessage()]
    assert len(done) == 1 and "elapsed=" in done[0]


async def test_실패_로그에_스택트레이스가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """실패 callback만 나가고 로그가 없으면 LLM이 죽어도 흔적이 안 남습니다."""
    with caplog.at_level(logging.INFO):
        await _service(analyzer=_Analyzer(fails=True))(_job())

    failed = [r for r in caplog.records if "실패했습니다" in r.getMessage()]
    assert len(failed) == 1 and failed[0].exc_info is not None


async def test_보관분을_다시_보낼_때도_로그가_남는다(caplog: pytest.LogCaptureFixture) -> None:
    """LLM을 왜 안 돌렸는지가 로그에 없으면 분석이 멈춘 것처럼 보입니다."""
    with caplog.at_level(logging.INFO):
        await _service(archive=Archive(kept=RESULT))(_job())

    assert any("보관된 결과" in r.getMessage() for r in caplog.records)


class _Held(SingleFlight):
    """진짜 겹침을 봅니다. 잡고 있는 동안 같은 키의 두 번째 요청은 못 잡습니다."""

    def __init__(self) -> None:
        self.holding: set[str] = set()

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        if key in self.holding:
            yield False
            return
        self.holding.add(key)
        try:
            yield True
        finally:
            self.holding.discard(key)


class _Slow(_Analyzer):
    """분석이 도는 **중간에** 두 번째 요청이 오게 만듭니다."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def analyze(
        self, transcript: Transcript, *, ledger: CandidateLedger | None = None, run_key: str
    ) -> AnalysisResult:
        self.run_keys.append(run_key)
        self.ledgers.append(ledger)
        self.entered.set()
        await self.release.wait()
        return RESULT


def _ledger(snapshot_key: str) -> CandidateLedger:
    return CandidateLedger(candidates=(), snapshot_key=snapshot_key)


async def _overlap() -> tuple[_Slow, _Notifier]:
    """A가 도는 중에 같은 `analysisId`로 B가 옵니다. B의 원장은 다릅니다."""
    analyzer, notifier, gate = _Slow(), _Notifier(), _Held()
    service = _service(analyzer=analyzer, notifier=notifier, running=gate)
    first = asyncio.create_task(service(_job(ledger=_ledger("A"))))
    await asyncio.wait_for(analyzer.entered.wait(), timeout=1)
    await service(_job(ledger=_ledger("B")))
    analyzer.release.set()
    await first
    return analyzer, notifier


async def test_분석이_도는_중에_온_같은_잡은_분석기를_다시_안_부른다() -> None:
    analyzer, _ = await _overlap()

    assert len(analyzer.ledgers) == 1


async def test_겹친_요청의_원장이_진행_중인_입력을_덮지_않는다() -> None:
    """**첫 payload가 그 잡의 정본입니다.** 뒤 요청의 원장은 쓰이지 않습니다."""
    analyzer, _ = await _overlap()

    assert analyzer.ledgers[0] is not None and analyzer.ledgers[0].snapshot_key == "A"


async def test_겹친_요청은_callback을_따로_내지_않는다() -> None:
    """건너뛴 요청이 결과를 또 보내면 heymoa-server가 같은 잡을 두 번 처리합니다."""
    _, notifier = await _overlap()

    assert notifier.told == ["succeeded"]
