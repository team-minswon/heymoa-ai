from typing import Protocol

from heymoa_ai.analysis.domain.entities import AnalysisResult, Transcript
from heymoa_ai.analysis.domain.errors import AnalysisFailedError

__all__ = ["AnalysisNotifier", "AnalysisResultStore", "TranscriptAnalyzer"]


class TranscriptAnalyzer(Protocol):
    async def analyze(
        self, transcript: Transcript, *, run_key: str, note_id: str = ""
    ) -> AnalysisResult:
        """`note_id`는 임베딩의 멱등 키입니다. `run_key`(=`analysis_id`)와 다릅니다 —
        재분석하면 `analysis_id`는 바뀌고 `note_id`는 그대로입니다."""
        ...


class AnalysisResultStore(Protocol):
    """이미 끝낸 분석의 결과. 요청의 진행 상태는 heymoa-server가 갖습니다."""

    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...


class AnalysisNotifier(Protocol):
    async def succeeded(
        self, callback_url: str, analysis_id: str, result: AnalysisResult
    ) -> None: ...

    async def failed(
        self, callback_url: str, analysis_id: str, failure: AnalysisFailedError
    ) -> None: ...

    """**wire 에러 코드는 여기 안 옵니다.** 도메인 실패를 그대로 넘기고 계약 코드로
    옮기는 것은 어댑터가 합니다 — use case가 wire 어휘를 알면 그 계층을 못 갈아끼웁니다.
    """
