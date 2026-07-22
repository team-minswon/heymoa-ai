"""큐 port가 domain이 아니라 여기 있는 이유.

`AnalysisJob`은 application의 타입이다. 이 port를 domain에 두면
domain이 application을 import하게 되어 의존 방향이 뒤집힌다.
"""

from typing import Protocol

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["AnalysisQueue"]


class AnalysisQueue(Protocol):
    """받았다는 것만 보장한다.

    **언제 처리되는지는 약속하지 않는다.** "반환되면 이미 시작됐다"를 약속하면
    Redis를 거치는 구현이 그걸 지킬 수 없다.
    """

    async def enqueue(self, job: AnalysisJob) -> None: ...
