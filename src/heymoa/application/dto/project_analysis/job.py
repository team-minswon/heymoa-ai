from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "ProjectPurpose",
    "ProjectAnalysisRequest",
    "ProjectAnalysisJob",
    "ProjectFailure",
    "ProjectSuccess",
]


class ProjectPurpose(StrEnum):
    CONCEPT_SUMMARY = "CONCEPT_SUMMARY"


@dataclass(frozen=True, slots=True)
class ProjectAnalysisRequest:
    request_id: Tsid
    purpose: ProjectPurpose
    inputs: ProjectInput
    callback: CallbackTarget
    previous_run_id: Tsid | None = None


@dataclass(frozen=True, slots=True)
class ProjectAnalysisJob:
    request: ProjectAnalysisRequest
    run_id: Tsid
    input_version: str

    def __post_init__(self) -> None:
        if not self.input_version.strip() or self.run_id == self.request.previous_run_id:
            raise ValueError("새 실행 식별자와 고정 입력 버전이 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectFailure:
    code: str
    detail: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.detail.strip():
            raise ValueError("프로젝트 분석 실패에는 오류 코드와 설명이 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectSuccess:
    version: Tsid
    result: ProjectSummary
