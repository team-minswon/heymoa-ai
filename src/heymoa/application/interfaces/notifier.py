from abc import ABC, abstractmethod

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.exceptions import AnalysisFailedError

__all__ = ["AnalysisNotifier"]


class AnalysisNotifier(ABC):
    @abstractmethod
    async def succeeded(
        self, target: CallbackTarget, analysis_id: str, result: AnalysisResult
    ) -> None: ...

    @abstractmethod
    async def failed(
        self, target: CallbackTarget, analysis_id: str, failure: AnalysisFailedError
    ) -> None: ...
