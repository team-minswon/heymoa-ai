from typing import Protocol

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["AnalysisQueue"]


class AnalysisQueue(Protocol):
    """`AnalysisJob`이 application 타입이라 domain에 못 둡니다.

    받았다는 것만 보장합니다. 언제 처리되는지까지 약속하면 Redis 구현이 못 지킵니다.
    """

    async def enqueue(self, job: AnalysisJob) -> None: ...
