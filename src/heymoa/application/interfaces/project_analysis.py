from typing import Protocol

from heymoa.application.dto.project_analysis.comparison import ProjectComparison
from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["ProjectGenerator"]


class ProjectGenerator(Protocol):
    async def compare(self, inputs: ProjectInput, run_id: Tsid) -> ProjectComparison:
        """현재 승인본·검토본으로 비교하고 번호를 복원합니다. 호출·파싱 오류와 취소는 전파합니다."""
        ...

    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        """원본 설명·현재 승인본으로 요약합니다. 비교 생성이나 회의 준비 판정을 실행하지 않습니다."""
        ...
