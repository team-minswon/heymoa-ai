"""분석 한 건의 시나리오.

분석하고, 결과를 보관하고, server에 알린다.

바깥과 닿는 부분이 전부 port 뒤에 있어서 테스트에 DB도 HTTP도 LLM도 필요 없다.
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
        # 어떤 이유로 실패했든 server는 결과를 기다리고 있다. 조용히 끝내면 안 된다.
        except Exception as exc:  # noqa: BLE001
            await self._notifier.failed(
                job.callback_url, job.analysis_id, LLM_PROVIDER_ERROR, str(exc)
            )
            return

        await self._results.save(job.analysis_id, result)
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)
