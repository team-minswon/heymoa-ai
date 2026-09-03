import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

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


class TranscriptAnalysisService:
    """회의 뒤 전사 전체를 분석해 결과를 callback 으로 돌려주는 use case 입니다.

    한 요청의 순서는 멱등 확인 → 보관분이 있으면 재전송 → 없으면 색인을 곁에서 돌리며 분석
    → 알림 → 보관입니다. 어떻게 끝나든 맡긴 쪽에 한 번은 알립니다.
    """

    def __init__(
        self,
        analyzer: TranscriptAnalyzer,
        archive: AnalysisArchive,
        notifier: AnalysisNotifier,
        indexing: TranscriptIndexingService,
        running: SingleFlight,
        indexing_timeout_seconds: float,
    ) -> None:
        self._analyzer = analyzer
        self._archive = archive
        self._notifier = notifier
        self._indexing = indexing
        self._running = running
        self._indexing_timeout = indexing_timeout_seconds

    async def __call__(self, job: AnalysisJob) -> None:
        """Args:
            job: 접수된 전사 전체와 callback 대상. 같은 `analysis_id` 가 동시에 오면 하나만 돕니다.

        같은 id 가 이미 도는 중이면 **아무것도 알리지 않고** 끝납니다. 그 요청은 서버
        워치독의 재요청이 보관분으로 받습니다.
        """
        async with self._running.claim(job.analysis_id) as claimed:
            if not claimed:
                logger.info("이미 돌고 있어서 건너뜁니다: analysis_id=%s", job.analysis_id)
                return
            await self._analyze_and_report(job)

    async def _analyze_and_report(self, job: AnalysisJob) -> None:
        """어떻게 끝나든 맡긴 쪽에 한 번은 알립니다.

        순서 제약이 넷입니다. 손으로 엮으면 하나를 고칠 때 다른 하나가 빠집니다.

        | 제약 | 어디가 지키나 |
        |---|---|
        | 알리는 것이 보관보다 먼저 | 아래 순서. 보관이 **멈추면** 맡긴 쪽 Job이 기다립니다 |
        | 알리는 것이 색인보다 먼저 | `_indexing_alongside`가 블록을 나갈 때 회수합니다 |
        | callback이 실패해도 보관은 된다 | `_notify_succeeded`가 예외를 삼킵니다. 보관분이 워치독 재요청의 복구 경로입니다 |
        | 어떻게 끝나든 색인을 회수한다 | `_indexing_alongside`의 `finally`. 취소도 포함입니다 |
        """
        if (kept := await self._load_archived(job.analysis_id)) is not None:
            logger.info("보관된 결과를 다시 보냅니다: analysis_id=%s", job.analysis_id)
            await self._notify_succeeded(job, kept)
            return

        # **어느 원장으로 돌렸는지 남깁니다.** 뒤 요청이 다른 원장을 들고 와도 이 줄은
        # 안 바뀝니다 — 보관된 결과는 재분석 없이 그대로 나가기 때문입니다.
        if job.ledger is not None:
            logger.info(
                "원장을 함께 읽습니다: analysis_id=%s candidates=%d snapshot_key=%s",
                job.analysis_id,
                len(job.ledger.candidates),
                job.ledger.snapshot_key,
            )
        started = time.perf_counter()
        async with self._indexing_alongside(job) as indexing:
            try:
                result = await self._analyzer.analyze(
                    job.transcript, ledger=job.ledger, run_key=job.analysis_id
                )
            # 종료 신호(`CancelledError`)는 `BaseException`이라 여기 안 걸리고 위로
            # 올라갑니다. 내려가는 중에 알리면 받는 쪽이 끝난 일로 압니다.
            except Exception as exc:  # noqa: BLE001
                # 요약이 죽으면 곁가지도 접습니다. 안 접으면 실패 통지가 색인만큼 늦습니다.
                indexing.cancel()
                await self._notify_failed(job, exc)
                return
            await self._notify_succeeded(job, result)
            logger.info(
                "분석을 마쳤습니다: analysis_id=%s elapsed=%.1fs sections=%s",
                job.analysis_id,
                time.perf_counter() - started,
                sorted(result.sections),
            )
            await self._archive_result(job.analysis_id, result)

    @asynccontextmanager
    async def _indexing_alongside(self, job: AnalysisJob) -> AsyncGenerator[asyncio.Task[None]]:
        """색인을 곁에서 돌립니다. **어떻게 나가든 회수합니다.**

        접을지는 부르는 쪽이 정합니다. 요약이 살았으면 끝까지 기다리고(그 상한은
        정책의 색인 상한), 죽었으면 부르는 쪽이 접습니다.

        예외나 취소로 빠져나가면 여기서 접습니다. 안 접으면 끝난 요청의 색인이 혼자
        남아 최대 1분 동안 DB를 갱신합니다.
        """
        indexing = asyncio.create_task(self._index_transcript_quietly(job))
        try:
            yield indexing
        except BaseException:
            indexing.cancel()
            raise
        finally:
            await asyncio.gather(indexing, return_exceptions=True)

    async def _notify_succeeded(self, job: AnalysisJob, result: AnalysisResult) -> None:
        """**알리기가 실패해도 뒤를 막지 않습니다.**

        callback HTTP가 500이나 타임아웃이면 보관과 색인 회수까지 건너뛰게 됩니다.
        그러면 워치독이 다시 물어봐도 보관분이 없어서 분석을 처음부터 다시 돕니다.
        """
        try:
            await self._notifier.notify_succeeded(job.callback, job.analysis_id, result)
        except Exception:  # noqa: BLE001
            logger.exception("성공을 알리지 못했습니다: analysis_id=%s", job.analysis_id)

    async def _notify_failed(self, job: AnalysisJob, exc: Exception) -> None:
        """**알리기가 실패해도 여기서 끝냅니다.** 안 삼키면 백그라운드 태스크 밖으로 새고,
        받는 쪽은 실패했다는 사실조차 못 받은 채 워치독만 기다립니다."""
        logger.exception("분석에 실패했습니다: analysis_id=%s", job.analysis_id)
        failure = exc if isinstance(exc, AnalysisFailedError) else AnalysisFailedError(str(exc))
        try:
            await self._notifier.notify_failed(job.callback, job.analysis_id, failure)
        except Exception:  # noqa: BLE001
            logger.exception("실패를 알리지 못했습니다: analysis_id=%s", job.analysis_id)

    async def _index_transcript_quietly(self, job: AnalysisJob) -> None:
        """색인이 실패해도 요약은 나갑니다. 그 노트가 검색에서 빠질 뿐입니다."""
        try:
            async with asyncio.timeout(self._indexing_timeout):
                await self._indexing.index_transcript(job.note_id, job.transcript)
        except Exception:  # noqa: BLE001
            logger.exception("전사를 색인하지 못했습니다: note_id=%s", job.note_id)

    async def _load_archived(self, analysis_id: str) -> AnalysisResult | None:
        """못 읽으면 새로 분석합니다. 여기서 새면 성공도 실패도 안 알리게 됩니다."""
        try:
            return await self._archive.load_result(analysis_id)
        except Exception:  # noqa: BLE001
            logger.exception("보관된 결과를 못 읽었습니다: analysis_id=%s", analysis_id)
            return None

    async def _archive_result(self, analysis_id: str, result: AnalysisResult) -> None:
        """이미 알린 뒤에 부릅니다. 실패하면 같은 요청이 왔을 때 다시 돌 뿐입니다."""
        try:
            await self._archive.save_result(analysis_id, result)
        except Exception:  # noqa: BLE001
            logger.exception("결과를 보관하지 못했습니다: analysis_id=%s", analysis_id)
