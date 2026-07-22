from typing import Protocol

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

__all__ = ["AnalysisNotifier", "AnalysisResultStore", "TranscriptAnalyzer"]


class TranscriptAnalyzer(Protocol):
    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult: ...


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
