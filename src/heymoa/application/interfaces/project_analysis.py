from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from heymoa.application.dto.project_analysis.input import ProjectSnapshotDto
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJobDto,
    ProjectAnalysisRequestDto,
    ProjectFailureDto,
    ProjectSuccessDto,
)
from heymoa.application.dto.project_analysis.run import ProjectAnalysisRunDto
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "ProjectAnalysisRequests",
    "ProjectGenerator",
    "ProjectResultGeneration",
    "ProjectResultNotifier",
    "ProjectAnalysisRunRepository",
]


class ProjectAnalysisRequests(Protocol):
    async def fetch(self, request_id: Tsid) -> ProjectAnalysisRequestDto | None:
        """큐 메시지에는 요청 ID 만 있어 본문을 server 에 되묻습니다.
        요청이 없거나 더 새 요청에 밀렸으면 None 이고, 다른 실패는 전파합니다."""
        ...


class ProjectGenerator(Protocol):
    async def summarize(self, project: ProjectSnapshotDto, run_id: Tsid) -> ProjectSummaryDto:
        """원본 설명·현재 승인본으로 요약하고 번호를 복원합니다. 호출·파싱 오류와 취소는 전파합니다."""
        ...


class ProjectResultGeneration(Protocol):
    async def generate(self, job: ProjectAnalysisJobDto) -> ProjectSummaryDto | ProjectFailureDto:
        """준비·생성 실패를 종결 값으로 반환하며 취소는 전파합니다."""
        ...


class ProjectResultNotifier(Protocol):
    async def notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
        """보관된 종결 결과를 전달하며 전달 오류는 전파합니다."""
        ...


class ProjectAnalysisRunRepository(Protocol):
    """저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다."""

    async def get_or_create(self, job: ProjectAnalysisJobDto) -> ProjectAnalysisRunDto:
        """같은 요청은 첫 실행을 반환합니다. 다른 입력·목적·callback 주소는 충돌입니다.
        이전 실행은 같은 프로젝트·목적의 종결 실행이어야 합니다. token은 보관하지 않습니다.
        """
        ...

    async def find_by_id(self, run_id: Tsid) -> ProjectAnalysisRunDto | None:
        """없는 실행만 None이며 조회·손상 오류는 전파합니다."""
        ...

    async def find_by_request_id(self, request_id: Tsid) -> ProjectAnalysisRunDto | None:
        """큐 메시지의 요청 ID 로 찾습니다. server 에 본문이 없어도 보관 결과를 다시 보내는 자리입니다."""
        ...

    async def update(
        self,
        run_id: Tsid,
        change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto],
    ) -> ProjectAnalysisRunDto:
        """행을 잠그고 `change(실행, 보관소 시계의 지금)` 을 적용해 저장합니다. 담당 잡기(`claim`) · 놓기(`unclaim` ·
        `drop_claim`) · 중단(`interrupt`) 같은 규칙은 Dto 가 갖고, 규칙이 올린 충돌은 그대로 올립니다."""
        ...

    async def try_update(
        self,
        run_id: Tsid,
        change: Callable[[ProjectAnalysisRunDto, datetime], ProjectAnalysisRunDto | None],
    ) -> ProjectAnalysisRunDto | None:
        """`change` 가 None 이면 아무것도 쓰지 않고 None 입니다. 담당 기한이 지난 실행만 이어받는(`reclaim_expired` ·
        `interrupt_expired`) 자리입니다."""
        ...

    async def renew_claim(self, run_id: Tsid, owner: Tsid, seconds: float) -> None:
        """소유자가 보관소 시계의 지금부터 `seconds` 만큼 담당 기한을 늘립니다. 규칙은
        `ProjectAnalysisRunDto.renew_claim` 과 같고, 넘겨받힌 뒤면 `ProjectRunConflictError` 입니다.
        주기마다 도는 쓰기라 입력 본문·결과를 읽지 않습니다."""
        ...

    async def update_result(
        self,
        run_id: Tsid,
        claimed_by: Tsid,
        result: ProjectSuccessDto | ProjectFailureDto,
    ) -> ProjectAnalysisRunDto:
        """담당자(claimed_by)를 검사해 결과와 버전을 원자적으로 보관합니다."""
        ...
