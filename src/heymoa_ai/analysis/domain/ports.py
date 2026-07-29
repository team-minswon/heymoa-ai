from typing import Protocol

from heymoa_ai.analysis.domain.entities import AnalysisResult, Transcript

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
        self, callback_url: str, analysis_id: str, code: str, message: str
    ) -> None: ...
