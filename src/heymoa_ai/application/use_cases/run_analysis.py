import asyncio
import logging
import time

from heymoa_ai.application.dto.analysis import AnalysisJob
from heymoa_ai.application.errors import LLM_PROVIDER_ERROR, TIMEOUT
from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.domain.errors import AnalysisTimeoutError
from heymoa_ai.domain.ports.analysis import (
    AnalysisNotifier,
    AnalysisResultStore,
    TranscriptAnalyzer,
)

__all__ = ["RunAnalysis"]

logger = logging.getLogger(__name__)


def _error_code(exc: BaseException) -> str:
    """server가 재시도할 가치가 있는지 판단할 수 있어야 합니다.

    provider별 타임아웃 타입을 아는 건 analyzer 구현입니다. 여기까지 올라올 땐
    이미 `AnalysisTimeoutError`로 감싸여 있습니다.
    `INVALID_TRANSCRIPT`는 오지 않습니다. 요청 검증에서 422로 막힙니다.
    """
    return TIMEOUT if isinstance(exc, AnalysisTimeoutError) else LLM_PROVIDER_ERROR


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
        except asyncio.CancelledError:
            # shutdown입니다. callback을 보내면 안 됩니다. server가 재요청하면 그때 처리합니다.
            raise
        # 어떤 이유로 실패했든 server는 결과를 기다립니다. 조용히 끝내면 안 됩니다.
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "분석이 실패했습니다: analysis_id=%s elapsed=%.1fs",
                job.analysis_id,
                time.perf_counter() - started,
            )
            await self._notifier.failed(
                job.callback_url, job.analysis_id, _error_code(exc), str(exc)
            )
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
