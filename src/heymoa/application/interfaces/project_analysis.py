from typing import Protocol

from heymoa.application.dto.project_analysis.input import ProjectSnapshot
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.run import ProjectRun
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = ["ProjectGenerator", "ProjectResultGeneration", "ProjectResultNotifier", "ProjectRuns"]


class ProjectGenerator(Protocol):
    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        """원본 설명·현재 승인본으로 요약하고 번호를 복원합니다. 호출·파싱 오류와 취소는 전파합니다."""
        ...


class ProjectResultGeneration(Protocol):
    async def generate(self, job: ProjectAnalysisJob) -> ProjectSummary | ProjectFailure:
        """준비·생성 실패를 종결 값으로 반환하며 취소는 전파합니다."""
        ...


class ProjectResultNotifier(Protocol):
    async def notify(self, run: ProjectRun, target: CallbackTarget) -> None:
        """보관된 종결 결과를 전달하며 전달 오류는 전파합니다."""
        ...


class ProjectRuns(Protocol):
    async def accept(self, job: ProjectAnalysisJob) -> ProjectRun:
        """같은 요청은 첫 실행을 반환합니다. 다른 입력·목적·callback 주소는 충돌입니다.
        이전 실행은 같은 프로젝트·목적의 종결 실행이어야 합니다. token은 보관하지 않습니다.
        """
        ...

    async def load(self, run_id: Tsid) -> ProjectRun | None:
        """없는 실행만 None이며 조회·손상 오류는 전파합니다."""
        ...

    async def start(self, run_id: Tsid, owner: Tsid, lease_seconds: float) -> ProjectRun:
        """접수 실행을 소유자와 임대 만료 시각(보관소 시계 + `lease_seconds`)을 한 번 적어 시작합니다.
        다른 상태는 충돌입니다."""
        ...

    async def interrupt_stale(self, run_id: Tsid) -> ProjectRun | None:
        """임대가 지난 실행을 보관소 시계로 판정해 같은 트랜잭션에서 중단으로 닫습니다. 임대가 남았으면
        None 입니다."""
        ...

    async def drop_lease(self, run_id: Tsid, owner: Tsid) -> ProjectRun:
        """소유자가 임대 만료를 보관소 시계의 지금으로 당깁니다. owner 가 다르면 충돌입니다."""
        ...

    async def save_result(
        self,
        run_id: Tsid,
        owner: Tsid,
        result: ProjectSuccess | ProjectFailure,
    ) -> ProjectRun:
        """실행 소유권을 검사해 결과와 버전을 원자적으로 보관합니다."""
        ...
