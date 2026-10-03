from typing import Protocol

from heymoa.application.dto.project_analysis.input import ProjectSnapshot
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.run import ProjectAnalysisRunDto
from heymoa.application.dto.project_analysis.summary import ProjectSummary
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
    async def fetch(self, request_id: Tsid) -> ProjectAnalysisRequest | None:
        """큐 메시지에는 요청 ID 만 있어 본문을 server 에 되묻습니다.
        요청이 없거나 더 새 요청에 밀렸으면 None 이고, 다른 실패는 전파합니다."""
        ...


class ProjectGenerator(Protocol):
    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        """원본 설명·현재 승인본으로 요약하고 번호를 복원합니다. 호출·파싱 오류와 취소는 전파합니다."""
        ...


class ProjectResultGeneration(Protocol):
    async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
        """준비·생성 실패를 종결 값으로 반환하며 취소는 전파합니다."""
        ...


class ProjectResultNotifier(Protocol):
    async def notify(self, run: ProjectAnalysisRunDto, target: CallbackTarget) -> None:
        """보관된 종결 결과를 전달하며 전달 오류는 전파합니다."""
        ...


class ProjectAnalysisRunRepository(Protocol):
    """저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다."""

    async def get_or_create(self, job: ProjectAnalysisJob) -> ProjectAnalysisRunDto:
        """같은 요청은 첫 실행을 반환합니다. 다른 입력·목적·callback 주소는 충돌입니다.
        이전 실행은 같은 프로젝트·목적의 종결 실행이어야 합니다. token은 보관하지 않습니다.
        """
        ...

    async def find_by_id(self, run_id: Tsid) -> ProjectAnalysisRunDto | None:
        """없는 실행만 None이며 조회·손상 오류는 전파합니다."""
        ...

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> ProjectAnalysisRunDto:
        """접수 실행을 소유자와 임대 만료 시각(보관소 시계 + `lease_seconds`)을 한 번 적어 시작합니다.
        다른 상태는 충돌입니다."""
        ...

    async def restart_stale(self, run_id: Tsid) -> ProjectAnalysisRunDto | None:
        """임대가 지난 실행을 보관소 시계로 판정해 같은 트랜잭션에서 넘겨받습니다(`ProjectAnalysisRunDto.restart_stale`).
        처음 끊긴 것은 접수로, 두 번째는 중단으로 닫습니다. 임대가 남았으면 None 입니다."""
        ...

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> ProjectAnalysisRunDto:
        """우리 종료로 끊긴 실행을 새 접수로 되돌립니다. 재시작 횟수는 그대로입니다. 실행 중이 아니거나
        owner 가 다르면 충돌입니다."""
        ...

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> ProjectAnalysisRunDto:
        """소유자가 임대 만료를 보관소 시계의 지금으로 당깁니다. owner 가 다르면 충돌입니다."""
        ...

    async def update_result(
        self,
        run_id: Tsid,
        owner: Tsid,
        result: ProjectSuccess | ProjectFailure,
    ) -> ProjectAnalysisRunDto:
        """실행 소유권을 검사해 결과와 버전을 원자적으로 보관합니다."""
        ...
