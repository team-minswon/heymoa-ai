"""callback이 보관보다도 색인보다도 먼저 나갑니다.

`behaviors.md`가 "저장 실패해도 callback이 먼저"라고 정했고, 설계는 "요약이 본체이고
색인은 곁가지"라고 정했습니다. 실패를 삼키는 것으로는 부족합니다 — **멈추는 것과
실패하는 것은 다릅니다.** 보관이나 색인이 멈추면 요약이 끝났는데도 맡긴 쪽의 Job이
계속 기다립니다 (codex 리뷰 P1·P2).
"""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import pytest

from heymoa.application.dto.analysis_job import AnalysisJob
from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.notifier import AnalysisNotifier
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.transcript_analysis import TranscriptAnalysisService
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.exceptions import AnalysisFailedError
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk

RESULT = AnalysisResult(sections={"overview": "요약"})


class _Slow:
    """멈춘 협력자입니다. 부르면 깨울 때까지 돌아오지 않습니다."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def block(self) -> None:
        self.entered.set()
        await self.release.wait()


class _Archive(AnalysisArchive):
    def __init__(self, slow: _Slow | None = None) -> None:
        self.slow = slow
        self.saved: list[str] = []

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        return None

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        if self.slow is not None:
            await self.slow.block()
        self.saved.append(analysis_id)


class _Notifier(AnalysisNotifier):
    def __init__(self, breaks: bool = False) -> None:
        self.told: list[str] = []
        self.breaks = breaks

    async def succeeded(
        self, callback: CallbackTarget, analysis_id: str, result: AnalysisResult
    ) -> None:
        self.told.append("succeeded")
        if self.breaks:
            raise RuntimeError("heymoa-server가 500을 줬습니다")

    async def failed(
        self, callback: CallbackTarget, analysis_id: str, error: AnalysisFailedError
    ) -> None:
        self.told.append("failed")


class _Analyzer(TranscriptAnalyzer):
    def __init__(self, fails: bool = False) -> None:
        self.fails = fails

    async def analyze(self, transcript: Transcript, run_key: str) -> AnalysisResult:
        if self.fails:
            raise AnalysisFailedError("요약이 죽었습니다")
        return RESULT


class _Search:
    def __init__(self, slow: _Slow | None = None) -> None:
        self.slow = slow
        self.indexed = False

    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        if self.slow is not None:
            await self.slow.block()
        self.indexed = True

    async def find_similar(self, scope: object, query: str, limit: int) -> list[object]:
        return []


class _Measure:
    def size_of(self, text: str) -> int:
        return len(text)


class _Free(SingleFlight):
    """겹침이 없는 상황입니다. 이 테스트가 보는 것은 순서라서 항상 통과시킵니다."""

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield True


MAX_CHUNK_SIZE = 500

FAKE_TOKEN = "not-a-secret"  # noqa: S105 — 테스트용 자리표시자입니다


def _job() -> AnalysisJob:
    return AnalysisJob(
        analysis_id="a-1",
        note_id="n-1",
        callback=CallbackTarget(url="https://server.internal/cb", token=FAKE_TOKEN),
        transcript=Transcript(
            segments=(
                TranscriptSegment(text="첫 줄입니다", start_ms=0, end_ms=1000),
                TranscriptSegment(text="둘째 줄입니다", start_ms=1000, end_ms=2000),
            )
        ),
    )


def _service(
    *,
    analyzer: _Analyzer | None = None,
    archive: _Archive | None = None,
    search: _Search | None = None,
    notifier: _Notifier | None = None,
) -> TranscriptAnalysisService:
    indexing = TranscriptIndexingService(
        search or _Search(),  # type: ignore[arg-type]
        _Measure(),  # type: ignore[arg-type]
        MAX_CHUNK_SIZE,
    )
    return TranscriptAnalysisService(
        analyzer or _Analyzer(),
        archive or _Archive(),
        notifier or _Notifier(),
        indexing,
        _Free(),
    )


async def test_보관이_멈춰도_callback이_나간다() -> None:
    slow = _Slow()
    notifier = _Notifier()
    service = _service(archive=_Archive(slow), notifier=notifier)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    assert notifier.told == ["succeeded"]
    slow.release.set()
    await running


async def test_색인이_멈춰도_callback이_나간다() -> None:
    slow = _Slow()
    notifier = _Notifier()
    service = _service(search=_Search(slow), notifier=notifier)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    assert notifier.told == ["succeeded"]
    slow.release.set()
    await running


async def test_알린_뒤에_보관한다() -> None:
    archive = _Archive()
    service = _service(archive=archive)
    await service(_job())
    assert archive.saved == ["a-1"]


async def test_색인도_끝까지_회수한다() -> None:
    """알린 뒤이지만 버리지는 않습니다. 안 회수하면 색인이 혼자 남습니다."""
    search = _Search()
    await _service(search=search)(_job())
    assert search.indexed


async def test_요약이_죽으면_색인을_접는다() -> None:
    """안 접으면 실패 통지가 색인만큼 늦습니다."""
    search = _Search(_Slow())
    await _service(analyzer=_Analyzer(fails=True), search=search)(_job())
    assert not search.indexed


async def test_요약이_죽으면_실패를_알린다() -> None:
    notifier = _Notifier()
    await _service(analyzer=_Analyzer(fails=True), notifier=notifier)(_job())
    assert notifier.told == ["failed"]


async def test_알리기가_실패해도_보관은_한다() -> None:
    """보관분이 워치독 재요청의 복구 경로입니다. 없으면 분석을 처음부터 다시 돕니다."""
    archive = _Archive()
    await _service(archive=archive, notifier=_Notifier(breaks=True))(_job())
    assert archive.saved == ["a-1"]


async def test_알리기가_실패해도_색인을_회수한다() -> None:
    search = _Search()
    await _service(search=search, notifier=_Notifier(breaks=True))(_job())
    assert search.indexed


async def test_요청이_취소되면_색인도_접힌다() -> None:
    """안 접으면 끝난 요청의 색인이 혼자 남아 최대 1분 동안 DB를 갱신합니다."""
    slow = _Slow()
    search = _Search(slow)
    service = _service(analyzer=_Hanging(), search=search)
    running = asyncio.create_task(service(_job()))
    await asyncio.wait_for(slow.entered.wait(), timeout=1)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert not search.indexed


class _Hanging(_Analyzer):
    """요약이 안 끝나는 사이에 요청이 취소되는 상황입니다."""

    async def analyze(self, transcript: Transcript, run_key: str) -> AnalysisResult:
        await asyncio.Event().wait()
        raise AssertionError("여기 오지 않습니다")
