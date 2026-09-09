from typing import Protocol

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectFailure,
    ProjectSuccess,
)
from heymoa.application.dto.project_analysis.links import CrossProjectLinks
from heymoa.application.dto.project_analysis.run import ProjectRun
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = ["ProjectGenerator", "ProjectResultGeneration", "ProjectResultNotifier", "ProjectRuns"]


class ProjectGenerator(Protocol):
    async def compare(self, inputs: ProjectInput, run_id: Tsid) -> ProjectComparison:
        """현재 승인본·검토본으로 비교하고 번호를 복원합니다. 호출·파싱 오류와 취소는 전파합니다."""
        ...

    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        """원본 설명·현재 승인본으로 요약합니다. 비교 생성이나 회의 준비 판정을 실행하지 않습니다."""
        ...

    async def link(self, inputs: ProjectInput, run_id: Tsid) -> CrossProjectLinks:
        """여러 프로젝트의 승인본으로 프로젝트 간 연결과 다음 프로젝트 제안을 냅니다. 번호를 복원합니다."""
        ...


class ProjectResultGeneration(Protocol):
    async def generate(
        self, job: ProjectAnalysisJob
    ) -> ProjectComparison | ProjectSummary | CrossProjectLinks | ProjectFailure:
        """준비·생성 실패를 종결 값으로 반환하며 취소는 전파합니다."""
        ...


class ProjectResultNotifier(Protocol):
    async def notify(self, run: ProjectRun, target: CallbackTarget) -> None:
        """보관된 종결 결과를 전달하며 전달 오류는 전파합니다."""
        ...


class ProjectRuns(Protocol):
    async def accept(self, job: ProjectAnalysisJob) -> ProjectRun:
        """같은 요청은 첫 실행을 반환합니다. 다른 입력·목적·callback 주소는 충돌입니다.
        이전 실행은 같은 프로젝트·회의·목적의 종결 실행이어야 합니다. token은 보관하지 않습니다.
        """
        ...

    async def load(self, run_id: Tsid) -> ProjectRun | None:
        """없는 실행만 None이며 조회·손상 오류는 전파합니다."""
        ...

    async def start(self, run_id: Tsid, owner: Tsid) -> ProjectRun:
        """실행 lock 아래 접수 상태를 소유자와 함께 시작합니다."""
        ...

    async def save_result(
        self,
        run_id: Tsid,
        owner: Tsid,
        result: ProjectSuccess | ProjectFailure,
    ) -> ProjectRun:
        """실행 소유권을 검사해 목적에 맞는 결과와 버전을 원자적으로 보관합니다."""
        ...

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> ProjectRun:
        """lock을 획득한 호출자가 이전 소유자를 대조해 미완료 실행을 종결합니다."""
        ...
