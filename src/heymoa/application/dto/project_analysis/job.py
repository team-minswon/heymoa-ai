from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.project_analysis.input import ProjectInputDto
from heymoa.application.dto.project_analysis.summary import ProjectSummaryDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget

__all__ = [
    "ProjectPurpose",
    "ProjectAnalysisRequestDto",
    "ProjectAnalysisJobDto",
    "ProjectFailureDto",
    "ProjectSuccessDto",
]


class ProjectPurpose(StrEnum):
    CONCEPT_SUMMARY = "CONCEPT_SUMMARY"


@dataclass(frozen=True, slots=True)
class ProjectAnalysisRequestDto:
    request_id: Tsid
    purpose: ProjectPurpose
    inputs: ProjectInputDto
    callback: CallbackTarget


@dataclass(frozen=True, slots=True)
class ProjectAnalysisJobDto:
    request: ProjectAnalysisRequestDto
    run_id: Tsid
    input_version: str

    def __post_init__(self) -> None:
        if not self.input_version.strip():
            raise ValueError("고정 입력 버전이 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectFailureDto:
    code: str
    detail: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.detail.strip():
            raise ValueError("프로젝트 분석 실패에는 오류 코드와 설명이 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectSuccessDto:
    version: Tsid
    result: ProjectSummaryDto
