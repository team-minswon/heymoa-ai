import asyncio
from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import ProjectInput, ProjectSnapshot
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectFailure,
    ProjectPurpose,
)
from heymoa.application.dto.project_analysis.summary import ProjectSummary
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.project_analysis import ProjectInputTooLargeError
from heymoa.application.services.project_generation import ProjectGenerationService
from tests.unit.application.project_analysis import test_references as references

snapshot = references.snapshot
inputs = references.inputs


class Generator:
    def __init__(self, error: BaseException | None = None) -> None:
        self.calls = 0
        self.error = error

    async def summarize(self, project: ProjectSnapshot, run_id: Tsid) -> ProjectSummary:
        self.calls += 1
        if self.error:
            raise self.error
        return ProjectSummary((), "원본 기준", "추가 근거 필요")


def job(inputs: ProjectInput) -> ProjectAnalysisJob:
    return ProjectAnalysisJob(
        ProjectAnalysisRequest(
            Tsid(50),
            ProjectPurpose.CONCEPT_SUMMARY,
            inputs,
            CallbackTarget("http://server/callback", None),
        ),
        Tsid(51),
        "input-1",
    )


async def test_요약은_승인본으로_생성합니다(inputs: ProjectInput) -> None:
    generator = Generator()
    result = await ProjectGenerationService(generator).generate(job(inputs))
    assert (generator.calls, isinstance(result, ProjectSummary)) == (1, True)


async def test_불완전_승인본을_빈_첫_프로젝트로_판정하지_않습니다(inputs: ProjectInput) -> None:
    generator = Generator()
    changed = replace(inputs, project=replace(inputs.project, complete=False))
    result = await ProjectGenerationService(generator).generate(job(changed))
    assert (generator.calls, isinstance(result, ProjectFailure) and result.code) == (
        0,
        "NEW_SOURCE_REQUIRED",
    )


async def test_요약할_원본이_없으면_모델_없이_불가_사유를_보존합니다(inputs: ProjectInput) -> None:
    generator = Generator()
    project = replace(inputs.project, items=(), relations=(), evidence=())
    result = await ProjectGenerationService(generator).generate(job(ProjectInput(project)))
    assert (
        generator.calls,
        isinstance(result, ProjectSummary) and bool(result.unavailable_reason),
    ) == (0, True)


@pytest.mark.parametrize(
    "error,code",
    [
        (ValueError("private-output"), "INVALID_OUTPUT"),
        (ProjectInputTooLargeError("private-input"), "INPUT_TOO_LARGE"),
        (TimeoutError(), "GENERATION_TIMEOUT"),
        (OSError("private-provider"), "GENERATION_FAILED"),
    ],
)
async def test_생성_실패는_코드로_종결하고_본문을_노출하지_않습니다(
    inputs: ProjectInput, error: Exception, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    generator = Generator(error)
    result = await ProjectGenerationService(generator).generate(job(inputs))
    assert (
        generator.calls,
        isinstance(result, ProjectFailure) and result.code,
        "private-" in caplog.text,
    ) == (1, code, False)


async def test_취소를_실패나_성공_결과로_바꾸지_않습니다(inputs: ProjectInput) -> None:
    with pytest.raises(asyncio.CancelledError):
        await ProjectGenerationService(Generator(asyncio.CancelledError())).generate(job(inputs))
