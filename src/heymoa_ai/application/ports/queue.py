"""큐 port가 domain이 아니라 여기 있는 이유 — `AnalysisJob`(application DTO)을 받는다.
domain이 application을 import하면 의존 방향이 뒤집힌다.
"""

from typing import Protocol

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["AnalysisQueue"]


class AnalysisQueue(Protocol):
    """접수만 보장한다. **실행 시점은 구현이 정한다** —
    "반환 시점에 시작됐다"를 약속하면 워커 구현이 그걸 못 지킨다.
    """

    async def enqueue(self, job: AnalysisJob) -> None: ...
