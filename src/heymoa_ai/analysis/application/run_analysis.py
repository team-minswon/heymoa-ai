import logging
import time

from heymoa_ai.analysis.application.dto import AnalysisJob
from heymoa_ai.analysis.domain.entities import AnalysisResult
from heymoa_ai.analysis.domain.errors import AnalysisFailedError
from heymoa_ai.analysis.domain.ports import (
    AnalysisNotifier,
    AnalysisResultStore,
    TranscriptAnalyzer,
)

__all__ = ["RunAnalysis"]

logger = logging.getLogger(__name__)


class RunAnalysis:
    def __init__(
        self,
        analyzer: TranscriptAnalyzer,
        results: AnalysisResultStore,
        notifier: AnalysisNotifier,
    ) -> None:
        self._analyzer = analyzer
        self._results = results
        self._notifier = notifier

    async def __call__(self, job: AnalysisJob) -> None:
        cached = await self._load_cached(job.analysis_id)
        if cached is not None:
            logger.info("보관된 결과를 다시 보냅니다: analysis_id=%s", job.analysis_id)
            await self._notifier.succeeded(job.callback_url, job.analysis_id, cached)
            return

        started = time.perf_counter()
        try:
            result = await self._analyzer.analyze(
                job.to_transcript(), run_key=job.analysis_id, note_id=job.note_id
            )
        # 어떤 이유로 실패했든 server는 결과를 기다립니다. 조용히 끝내면 안 됩니다.
        # **shutdown은 여기 안 걸립니다** — `CancelledError`가 `BaseException`이라
        # 그대로 위로 올라가고, 그래서 종료 중에 callback을 보내지 않습니다.
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "분석이 실패했습니다: analysis_id=%s elapsed=%.1fs",
                job.analysis_id,
                time.perf_counter() - started,
            )
            failure = exc if isinstance(exc, AnalysisFailedError) else AnalysisFailedError(str(exc))
            await self._notifier.failed(job.callback_url, job.analysis_id, failure)
            return

        await self._store(job.analysis_id, result)
        logger.info(
            "분석을 마쳤습니다: analysis_id=%s elapsed=%.1fs "
            "overview=%d action_items=%d insights=%d",
            job.analysis_id,
            time.perf_counter() - started,
            len(result.overview),
            len(result.action_items),
            len(result.insights),
        )
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)

    async def _load_cached(self, analysis_id: str) -> AnalysisResult | None:
        """저장소는 재분석을 아끼는 캐시일 뿐입니다. 못 읽으면 그냥 새로 분석합니다.

        여기서 예외가 새면 소비자가 받아서 로그만 남깁니다. server는 성공도 실패도
        못 받고 잡이 열린 채로 남습니다. DB 장애로 callback을 통째로 잃지 않게 삼킵니다.
        """
        try:
            return await self._results.get(analysis_id)
        except Exception:  # noqa: BLE001
            logger.exception("멱등성 캐시를 못 읽었습니다: analysis_id=%s", analysis_id)
            return None

    async def _store(self, analysis_id: str, result: AnalysisResult) -> None:
        """저장에 실패해도 분석은 이미 끝났습니다. 결과를 보내는 게 먼저입니다.

        대신 재요청이 오면 LLM을 다시 돌립니다 — 비용만 들고 계약은 지켜집니다.
        """
        try:
            await self._results.save(analysis_id, result)
        except Exception:  # noqa: BLE001
            logger.exception("결과를 저장하지 못했습니다: analysis_id=%s", analysis_id)
