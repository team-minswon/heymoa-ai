from abc import ABC, abstractmethod

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript

__all__ = ["TranscriptAnalyzer"]


class TranscriptAnalyzer(ABC):
    @abstractmethod
    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult:
        """끝내지 못하면 `AnalysisFailedError` 계열을 던집니다."""
