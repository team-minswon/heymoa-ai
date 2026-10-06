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

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    async def get_or_create(self, job: MeetingAnalysisJobDto) -> MeetingAnalysisRunDto:
        """같은 request_id는 첫 run_id를 반환합니다. 입력·요청 영역·callback 주소·이전 실행이
        다르면 충돌이며 callback token은 보관·비교하지 않습니다. 새 요청은 별도 실행입니다.
        """
        ...

    async def find_by_id(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        """없는 실행만 None입니다. 손상·조회 오류는 전파하고 보관 본문은 재해석하지 않습니다."""
        ...

    async def find_by_request_id(self, request_id: Tsid) -> MeetingAnalysisRunDto | None:
        """큐 메시지의 요청 ID 로 찾습니다. server 에 본문이 없어도 보관 결과를 다시 보내는 자리입니다."""
        ...

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto],
    ) -> MeetingAnalysisRunDto:
        """행을 잠그고 `change(실행, 보관소 시계의 지금)` 을 적용해 저장합니다. 담당 잡기(`claim`) · 놓기(`unclaim` ·
        `drop_claim`) · 중단(`interrupt`) 같은 규칙은 Dto 가 갖고, 규칙이 올린 충돌은 그대로 올립니다."""
        ...

    async def try_update(
        self,
        run_id: Tsid,
        change: Callable[[MeetingAnalysisRunDto, datetime], MeetingAnalysisRunDto | None],
    ) -> MeetingAnalysisRunDto | None:
        """`change` 가 None 이면 아무것도 쓰지 않고 None 입니다. 담당 기한이 지난 실행만 이어받는(`reclaim_expired` ·
        `interrupt_expired`) 자리입니다."""
        ...

    async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
        """소유자가 보관소 시계의 지금부터 `seconds` 만큼 담당 기한을 늘립니다. 규칙은
        `MeetingAnalysisRunDto.renew_claim` 과 같고, 넘겨받힌 뒤면 `MeetingRunConflictError` 입니다.
        주기마다 도는 쓰기라 입력 본문·결과를 읽지 않습니다."""
        ...

    async def update_region(
        self,
        run_id: Tsid,
        claimed_by: Tsid,
        region: AnalysisRegion,
        result: RegionSuccessDto[RegionResult] | RegionFailureDto,
    ) -> MeetingAnalysisRunDto:
        """담당자(claimed_by)의 요청 영역만 보관합니다. 같은 결과는 멱등이며 변경은 충돌입니다.
        모든 요청 영역의 결과가 있으면 종결하고, 보관 실패는 호출자에게 전파합니다.
        """
        ...
