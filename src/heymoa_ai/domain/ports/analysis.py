"""분석이 바깥에 요구하는 것. 구현은 infrastructure에 있다."""

from typing import Protocol

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

__all__ = ["AnalysisNotifier", "AnalysisResultStore", "TranscriptAnalyzer"]


class TranscriptAnalyzer(Protocol):
    """전사 하나를 결과 하나로. 병렬·재시도·프롬프트는 전부 구현의 몫이다."""

    async def analyze(self, transcript: Transcript) -> AnalysisResult: ...


class AnalysisResultStore(Protocol):
    """멱등성 캐시. 잡의 상태 머신이 아니다 — 그건 heymoa-server 소유다."""

    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...


class AnalysisNotifier(Protocol):
    """결과를 heymoa-server로 돌려보낸다."""

    async def succeeded(
        self, callback_url: str, analysis_id: str, result: AnalysisResult
    ) -> None: ...

    async def failed(
        self, callback_url: str, analysis_id: str, code: str, message: str
    ) -> None: ...
