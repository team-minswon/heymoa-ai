import asyncio

from heymoa_ai.application.dto.analysis import AnalysisJob
from heymoa_ai.application.errors import LLM_PROVIDER_ERROR, TIMEOUT
from heymoa_ai.domain.errors import AnalysisTimeoutError
from heymoa_ai.domain.ports.analysis import (
    AnalysisNotifier,
    AnalysisResultStore,
    TranscriptAnalyzer,
)

__all__ = ["RunAnalysis"]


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
        cached = await self._results.get(job.analysis_id)
        if cached is not None:
            await self._notifier.succeeded(job.callback_url, job.analysis_id, cached)
            return

        try:
            result = await self._analyzer.analyze(job.to_transcript())
        except asyncio.CancelledError:
            # shutdown입니다. callback을 보내면 안 됩니다. server가 재요청하면 그때 처리합니다.
            raise
        # 어떤 이유로 실패했든 server는 결과를 기다립니다. 조용히 끝내면 안 됩니다.
        except Exception as exc:  # noqa: BLE001
            await self._notifier.failed(
                job.callback_url, job.analysis_id, _error_code(exc), str(exc)
            )
            return

        await self._results.save(job.analysis_id, result)
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)
