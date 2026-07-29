from abc import ABC, abstractmethod

from domain.analysis import AnalysisResult

__all__ = ["AnalysisResultRepository"]


class AnalysisResultRepository(ABC):
    @abstractmethod
    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    @abstractmethod
    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...
