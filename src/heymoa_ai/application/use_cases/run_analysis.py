"""분석 한 건의 시나리오.

부수효과가 전부 port 뒤에 있어서 테스트가 DB·HTTP·LLM 없이 돈다.
"""

from heymoa_ai.application.dto.analysis import AnalysisJob
from heymoa_ai.domain.ports.analysis import (
    AnalysisNotifier,
    AnalysisResultStore,
    TranscriptAnalyzer,
)

__all__ = ["RunAnalysis"]

LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"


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
        except Exception as exc:  # noqa: BLE001 — 어떤 실패든 callback으로 나가야 한다
            await self._notifier.failed(
                job.callback_url, job.analysis_id, LLM_PROVIDER_ERROR, str(exc)
            )
            return

        await self._results.save(job.analysis_id, result)
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)
