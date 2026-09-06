from abc import ABC, abstractmethod

from heymoa.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisArchive"]


class AnalysisArchive(ABC):
    """요청이 어디까지 갔는지는 여기 없습니다. 맡긴 쪽이 갖습니다."""

    @abstractmethod
    async def load_result(self, analysis_id: str) -> AnalysisResult | None: ...

    @abstractmethod
    async def save_result(self, analysis_id: str, result: AnalysisResult) -> None: ...
