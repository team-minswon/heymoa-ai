from abc import ABC, abstractmethod

from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.snapshot import LiveSnapshot

__all__ = ["ContextClassifier"]


class ContextClassifier(ABC):
    @abstractmethod
    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        """계약 위반과 일시 실패만 typed error로, 예상 밖 실패는 원형으로 올립니다."""
