from datetime import datetime
from typing import Protocol

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import MeetingRun
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["MeetingRuns"]


class MeetingRuns(Protocol):
    """고정 요청과 결과를 원자적으로 보관합니다. 보관 오류를 정상 빈 결과로 바꾸지 않습니다."""

    async def accept(self, job: MeetingAnalysisJob) -> MeetingRun:
        """같은 request_id는 첫 run_id를 반환합니다. 입력·요청 영역·callback 주소·이전 실행이
        다르면 충돌이며 callback token은 보관·비교하지 않습니다. 새 요청은 별도 실행입니다.
        """
        ...

    async def load(self, run_id: Tsid) -> MeetingRun | None:
        """없는 실행만 None입니다. 손상·조회 오류는 전파하고 보관 본문은 재해석하지 않습니다."""
        ...

    async def start(self, run_id: Tsid, owner: Tsid, lease_expires_at: datetime) -> MeetingRun:
        """접수 실행만 시작하고 소유자와 임대 만료 시각을 함께 보관합니다. 다른 상태는 충돌입니다 —
        같은 요청을 다른 태스크가 먼저 시작했다는 뜻입니다."""
        ...

    async def renew_lease(
        self, run_id: Tsid, owner: Tsid, lease_expires_at: datetime
    ) -> MeetingRun:
        """소유자가 임대 만료 시각을 옮깁니다. 종결한 실행은 그대로 돌려주고, owner 가 다르면
        충돌입니다 — 다른 태스크가 넘겨받았다는 뜻입니다."""
        ...

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingRun:
        """기록된 owner의 요청 영역만 보관합니다. 같은 결과는 멱등이며 변경은 충돌입니다.
        모든 요청 영역의 결과가 있으면 종결하고, 보관 실패는 호출자에게 전파합니다.
        """
        ...

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        """임대가 지난 실행을 본 호출자가 보관된 이전 owner를 비교값으로 전달합니다.
        expected_owner가 다르면 충돌입니다 — 다른 태스크가 먼저 넘겨받았다는 뜻입니다. 기존 결과는 유지하고 미완료 영역만 중단 실패로
        종결합니다. 이미 종결된 실행은 그대로 반환하며 늦은 변경 쓰기는 거절합니다."""
        ...

    async def restart(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        """`interrupt` 와 같은 자리에서 부릅니다. 부분 결과를 버리고 접수로 돌립니다.
        이미 한 번 돌렸거나 실행 중이 아니면 충돌입니다."""
        ...

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        """우리 종료로 끊긴 실행을 새 접수로 되돌립니다. 재시작 횟수는
        그대로입니다. 실행 중이 아니거나 owner 가 다르면 충돌입니다."""
        ...
