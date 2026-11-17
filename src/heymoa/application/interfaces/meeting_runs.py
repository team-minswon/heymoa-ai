from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingAnalysisRunRepository"]


class MeetingAnalysisRunRepository(Protocol):
    """고정 요청과 결과를 원자적으로 보관합니다. 보관 오류를 정상 빈 결과로 바꾸지 않습니다.

    저장 실패는 `StorageError` 로 올립니다.
    """

    async def get_or_create(self, job: MeetingAnalysisJobDto) -> MeetingAnalysisRunDto:
        """요청의 실행을 찾거나 만듭니다. 같은 `request_id` 면 첫 실행을 돌려줍니다.

        입력·요청 영역·callback 주소·이전 실행이 다르면 충돌입니다. callback token 은 보관하지도 비교하지도
        않습니다.
        """
        ...

    async def find_by_id(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        """실행을 찾습니다. 보관 본문은 다시 해석하지 않습니다.

        Returns:
            없는 실행이면 None 입니다. 손상·조회 오류는 올립니다.
        """
        ...

    async def find_by_request_id(self, request_id: Tsid) -> MeetingAnalysisRunDto | None:
        """큐 메시지의 요청 ID 로 실행을 찾습니다. server 에 본문이 없어도 보관 결과를 다시 보낼 때 씁니다."""
        ...

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
    ) -> MeetingAnalysisRunDto:
        """행을 잠그고 `change(실행, 보관소 시계의 지금)` 을 적용해 저장합니다.

        담당 잡기·놓기·중단 같은 규칙은 `MeetingAnalysisRunDto` 가 갖고, 규칙이 올린 충돌은 그대로
        올립니다.
        """
        ...

    async def try_update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto | None],
    ) -> MeetingAnalysisRunDto | None:
        """`update` 와 같지만 `change` 가 None 을 돌려주면 아무것도 쓰지 않고 None 을 돌려줍니다."""
        ...

    async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
        """소유자의 담당 기한을 보관소 시계의 지금부터 `seconds` 초로 늘립니다.

        규칙은 `MeetingAnalysisRunDto.renew_claim` 과 같고, 입력 본문과 결과는 읽지 않습니다.

        Raises:
            MeetingRunConflictError: 다른 담당자에게 넘어갔습니다.
        """
        ...

    async def update_region(
        self,
        run_id: Tsid,
        claimed_by: Tsid,
        region: AnalysisRegion,
        result: RegionSuccessDto[RegionResult] | RegionFailureDto,
    ) -> MeetingAnalysisRunDto:
        """담당자(`claimed_by`)의 요청 영역 결과를 보관합니다. 같은 결과는 멱등이고 다른 결과는 충돌입니다.

        모든 요청 영역의 결과가 모이면 종결합니다. 보관 실패는 올립니다.
        """
        ...
