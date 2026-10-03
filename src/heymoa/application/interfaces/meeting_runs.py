from typing import Protocol

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import MeetingAnalysisRunDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingAnalysisRunRepository"]


class MeetingAnalysisRunRepository(Protocol):
    """고정 요청과 결과를 원자적으로 보관합니다. 보관 오류를 정상 빈 결과로 바꾸지 않습니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    async def get_or_create(self, job: MeetingAnalysisJob) -> MeetingAnalysisRunDto:
        """같은 request_id는 첫 run_id를 반환합니다. 입력·요청 영역·callback 주소·이전 실행이
        다르면 충돌이며 callback token은 보관·비교하지 않습니다. 새 요청은 별도 실행입니다.
        """
        ...

    async def find_by_id(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        """없는 실행만 None입니다. 손상·조회 오류는 전파하고 보관 본문은 재해석하지 않습니다."""
        ...

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> MeetingAnalysisRunDto:
        """접수 실행만 시작하고 소유자와 임대 만료 시각(보관소 시계 + `lease_seconds`)을 한 번 적습니다.
        다른 상태는 충돌입니다 — 같은 요청을 다른 태스크가 먼저 시작했다는 뜻입니다."""
        ...

    async def restart_stale(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        """임대가 지난 실행을 보관소 시계로 판정해 같은 트랜잭션에서 넘겨받습니다(`MeetingAnalysisRunDto.restart_stale`).
        임대가 남았으면 None 입니다."""
        ...

    async def interrupt_stale(self, run_id: Tsid) -> MeetingAnalysisRunDto | None:
        """`restart_stale` 과 같되 넘겨받은 실행을 중단으로 닫습니다."""
        ...

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> MeetingAnalysisRunDto:
        """소유자가 임대 만료를 보관소 시계의 지금으로 당깁니다. owner 가 다르면 충돌입니다."""
        ...

    async def update_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingAnalysisRunDto:
        """기록된 owner의 요청 영역만 보관합니다. 같은 결과는 멱등이며 변경은 충돌입니다.
        모든 요청 영역의 결과가 있으면 종결하고, 보관 실패는 호출자에게 전파합니다.
        """
        ...

    async def update_interrupted(self, run_id: Tsid, expected_owner: Tsid) -> MeetingAnalysisRunDto:
        """소유자가 자기 실행의 남은 영역을 중단으로 닫습니다. expected_owner가 다르면 충돌입니다.
        기존 결과는 유지하고, 이미 종결된 실행은 그대로 반환하며 늦은 변경 쓰기는 거절합니다."""
        ...

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingAnalysisRunDto:
        """우리 종료로 끊긴 실행을 새 접수로 되돌립니다. 재시작 횟수는
        그대로입니다. 실행 중이 아니거나 owner 가 다르면 충돌입니다."""
        ...
