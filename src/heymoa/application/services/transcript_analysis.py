import asyncio
import logging
import time

from heymoa.application.dto.analysis_job import AnalysisJob
from heymoa.application.interfaces.analysis_archive import AnalysisArchive
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.notifier import AnalysisNotifier
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import AnalysisFailedError

__all__ = ["TranscriptAnalysisService"]

logger = logging.getLogger(__name__)

INDEXING_TIMEOUT = 60.0
"""색인이 늘어져도 이만큼만 기다립니다."""


class TranscriptAnalysisService:
    def __init__(
        self,
        analyzer: TranscriptAnalyzer,
        archive: AnalysisArchive,
        notifier: AnalysisNotifier,
        indexing: TranscriptIndexingService,
        running: SingleFlight,
    ) -> None:
        self._analyzer = analyzer
        self._archive = archive
        self._notifier = notifier
        self._indexing = indexing
        self._running = running

    async def __call__(self, job: AnalysisJob) -> None:
        async with self._running.claim(job.analysis_id) as claimed:
            if not claimed:
                logger.info("이미 돌고 있어서 건너뜁니다: analysis_id=%s", job.analysis_id)
                return
            await self._fulfil(job)

    async def _fulfil(self, job: AnalysisJob) -> None:
        """어떻게 끝나든 맡긴 쪽에 한 번은 알립니다."""
        if (kept := await self._kept(job.analysis_id)) is not None:
            logger.info("보관된 결과를 다시 보냅니다: analysis_id=%s", job.analysis_id)
            await self._notifier.succeeded(job.callback, job.analysis_id, kept)
            return

        started = time.perf_counter()
        try:
            result = await self._produce(job)
        # 종료 신호(`CancelledError`)는 `BaseException`이라 여기 안 걸리고 위로 올라갑니다.
        # 내려가는 중에 알리면 받는 쪽이 끝난 일로 압니다.
        except Exception as exc:  # noqa: BLE001
            logger.exception("분석에 실패했습니다: analysis_id=%s", job.analysis_id)
            failure = exc if isinstance(exc, AnalysisFailedError) else AnalysisFailedError(str(exc))
            await self._notifier.failed(job.callback, job.analysis_id, failure)
            return

        await self._keep(job.analysis_id, result)
        logger.info(
            "분석을 마쳤습니다: analysis_id=%s elapsed=%.1fs sections=%s",
            job.analysis_id,
            time.perf_counter() - started,
            sorted(result.sections),
        )
        await self._notifier.succeeded(job.callback, job.analysis_id, result)

    async def _produce(self, job: AnalysisJob) -> AnalysisResult:
        """요약이 본체이고 색인은 곁가지입니다. 같이 돌립니다."""
        indexing = asyncio.create_task(self._index_quietly(job))
        try:
            return await self._analyzer.analyze(job.transcript, run_key=job.analysis_id)
        except BaseException:
            # 요약이 죽으면 곁가지도 접습니다. 안 접으면 종료와 실패 통지가 색인만큼 늦습니다.
            indexing.cancel()
            raise
        finally:
            await asyncio.gather(indexing, return_exceptions=True)

    async def _index_quietly(self, job: AnalysisJob) -> None:
        """색인이 실패해도 요약은 나갑니다. 그 노트가 검색에서 빠질 뿐입니다."""
        try:
            async with asyncio.timeout(INDEXING_TIMEOUT):
                await self._indexing(job.note_id, job.transcript)
        except Exception:  # noqa: BLE001
            logger.exception("전사를 색인하지 못했습니다: note_id=%s", job.note_id)

    async def _kept(self, analysis_id: str) -> AnalysisResult | None:
        """못 읽으면 새로 분석합니다. 여기서 새면 성공도 실패도 안 알리게 됩니다."""
        try:
            return await self._archive.get(analysis_id)
        except Exception:  # noqa: BLE001
            logger.exception("보관된 결과를 못 읽었습니다: analysis_id=%s", analysis_id)
            return None

    async def _keep(self, analysis_id: str, result: AnalysisResult) -> None:
        """보관에 실패해도 알리는 것이 먼저입니다. 같은 요청이 오면 다시 돌 뿐입니다."""
        try:
            await self._archive.save(analysis_id, result)
        except Exception:  # noqa: BLE001
            logger.exception("결과를 보관하지 못했습니다: analysis_id=%s", analysis_id)
