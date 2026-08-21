from abc import ABC, abstractmethod

from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ContextClassifier"]


class ContextClassifier(ABC):
    @abstractmethod
    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: Tsid
    ) -> ClassificationResult:
        """분류하지 못하면 실패를 빈 결과로 바꾸지 않고 예외를 올립니다."""
