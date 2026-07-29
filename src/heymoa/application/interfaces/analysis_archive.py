from abc import ABC, abstractmethod

from heymoa.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisArchive"]


class AnalysisArchive(ABC):
    """끝낸 분석을 보관합니다. 같은 요청이 다시 와도 안 돌리기 위한 것입니다.

    요청이 지금 어디까지 갔는지는 여기 없습니다. 그건 맡긴 쪽이 갖습니다.
    """

    @abstractmethod
    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    @abstractmethod
    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...
