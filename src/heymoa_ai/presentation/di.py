"""구현을 아는 유일한 곳. 갈아끼울 때 바뀌는 것도 여기뿐이다."""

import httpx

from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.domain.ports.analysis import AnalysisResultStore, TranscriptAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier
from heymoa_ai.infrastructure.queue import InProcessQueue

__all__ = ["build_analysis_queue", "build_http_client"]


def build_http_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.callback_timeout_seconds, transport=transport)


def build_analysis_queue(
    settings: Settings,
    analyzer: TranscriptAnalyzer,
    client: httpx.AsyncClient,
    results: AnalysisResultStore,
) -> InProcessQueue:
    use_case = RunAnalysis(analyzer=analyzer, results=results, notifier=HttpNotifier(client))
    return InProcessQueue(use_case, workers=settings.analysis_workers)
