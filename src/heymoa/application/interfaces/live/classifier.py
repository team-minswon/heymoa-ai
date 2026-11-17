from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto

__all__ = ["ContextClassifier"]


class ContextClassifier(ABC):
    @abstractmethod
    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        """스냅숏을 판정합니다. 계약 위반과 일시 실패는 typed error 로, 예상 밖 실패는 그대로 올립니다."""

    async def stream_results(
        self, snapshot: LiveSnapshotDto, *, run_key: str
    ) -> AsyncIterator[ClassificationResultDto]:
        """판정 결과를 나오는 대로 냅니다. 뒤 결과가 앞 결과를 대신하고, 마지막 결과가 `classify` 의 결과입니다.

        도중에 끊겨도 이미 낸 결과는 그대로 쓸 수 있는 완결된 결과입니다. 오류는 `classify` 와 같습니다.
        """
        yield await self.classify(snapshot, run_key=run_key)
